"""Local stdio MCP Server for Claude Desktop connecting to the Shared Google Calendar Backend API.

Configuration (via environment variables — never hardcode secrets):
  - BACKEND_API_URL: HTTPS base URL of the deployed FastAPI backend (e.g. https://your-backend.vercel.app)
  - MCP_API_KEY: User-scoped Bearer API key mapped to User A or User B on the backend
  - DEFAULT_TIMEZONE: Default IANA timezone (e.g. Asia/Kolkata)
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
from typing import Any, Optional
from zoneinfo import ZoneInfo

import httpx
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

load_dotenv()

BACKEND_API_URL = os.getenv("BACKEND_API_URL", "http://localhost:8000").rstrip("/")
MCP_API_KEY = os.getenv("MCP_API_KEY", "").strip()
DEFAULT_TIMEZONE = os.getenv("DEFAULT_TIMEZONE", "Asia/Kolkata").strip() or "Asia/Kolkata"

mcp = FastMCP("shared-google-calendar")

# Persistent pooled HTTP client so multi-turn voice calls reuse TCP/TLS connections
_http_client: Optional[httpx.Client] = None


def _get_http_client() -> httpx.Client:
    global _http_client
    if _http_client is None or _http_client.is_closed:
        _http_client = httpx.Client(
            timeout=20.0,
            limits=httpx.Limits(max_keepalive_connections=5, max_connections=10),
        )
    return _http_client


def _headers() -> dict[str, str]:
    if not MCP_API_KEY:
        raise RuntimeError(
            "MCP_API_KEY environment variable is not set. Configure your user-scoped Bearer token "
            "in claude_desktop_config.json or mcp_server/.env."
        )
    return {
        "Authorization": f"Bearer {MCP_API_KEY}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }


def _api_request(
    method: str,
    path: str,
    *,
    params: Optional[dict[str, Any]] = None,
    json_body: Optional[dict[str, Any]] = None,
) -> tuple[int, dict[str, Any]]:
    url = f"{BACKEND_API_URL}{path}"
    client = _get_http_client()
    resp = client.request(
        method=method,
        url=url,
        headers=_headers(),
        params=params,
        json=json_body,
    )
    try:
        data = resp.json()
    except Exception:
        data = {"detail": resp.text}
    return resp.status_code, data


def _format_conflict_for_agent(conflict_data: dict[str, Any]) -> str:
    payload = {
        "status": "conflict",
        "message": conflict_data.get("message", "The requested time slot has a scheduling conflict."),
        "working_hours": conflict_data.get("working_hours", "09:00–18:00 Asia/Kolkata"),
        "conflicts": conflict_data.get("conflicts", []),
        "alternatives": conflict_data.get("alternatives", []),
        "instruction": (
            "Clearly tell the user who booked the overlapping slot and its exact time range, "
            "present all available alternative time slots returned above, and ask which alternative "
            "they want to book in the next turn."
        ),
    }
    return json.dumps(payload, indent=2)


def _search_events_by_title(
    search_query: str,
    target_date: str = "",
    tz_name: str = DEFAULT_TIMEZONE,
) -> tuple[int, list[dict[str, Any]], Optional[str]]:
    tz = ZoneInfo(tz_name)
    if target_date.strip():
        day = datetime.fromisoformat(target_date.strip()[:10]).replace(tzinfo=tz)
        t_min = day.replace(hour=0, minute=0, second=0, microsecond=0)
        t_max = t_min + timedelta(days=1)
    else:
        now = datetime.now(tz)
        t_min = (now - timedelta(days=7)).replace(hour=0, minute=0, second=0, microsecond=0)
        t_max = (now + timedelta(days=30)).replace(hour=23, minute=59, second=59, microsecond=0)

    status_code, data = _api_request(
        "GET",
        "/events",
        params={
            "time_min": t_min.isoformat(),
            "time_max": t_max.isoformat(),
            "timezone": tz_name,
        },
    )
    if status_code != 200:
        return status_code, [], str(data.get("detail", "Failed to fetch events from backend."))

    needle = search_query.strip().lower()
    matches = [ev for ev in data.get("events", []) if needle in str(ev.get("title", "")).lower()]
    return 200, matches, None


@mcp.tool()
def get_current_time(timezone: str = DEFAULT_TIMEZONE) -> str:
    """Return the current date, day of week, and time in the requested IANA timezone.

    Always call this first when resolving relative voice commands like 'today', 'tomorrow',
    or 'this Friday'.
    """
    tz_name = timezone.strip() or DEFAULT_TIMEZONE
    tz = ZoneInfo(tz_name)
    now = datetime.now(tz)
    user_info: dict[str, Any] = {}
    try:
        code, me = _api_request("GET", "/auth/me")
        if code == 200:
            user_info = {"name": me.get("name"), "email": me.get("email")}
    except Exception:
        pass

    return json.dumps(
        {
            "status": "ok",
            "timezone": tz_name,
            "current_iso": now.isoformat(),
            "date": now.strftime("%Y-%m-%d"),
            "day_of_week": now.strftime("%A"),
            "time_12h": now.strftime("%I:%M %p").lstrip("0"),
            "authenticated_user": user_info,
        },
        indent=2,
    )


@mcp.tool()
def list_events(
    start_date: str,
    end_date: str,
    timezone: str = DEFAULT_TIMEZONE,
) -> str:
    """List events on the Shared Google Calendar between start_date and end_date (YYYY-MM-DD or ISO-8601)."""
    tz_name = timezone.strip() or DEFAULT_TIMEZONE
    tz = ZoneInfo(tz_name)

    start_val = start_date.strip()
    end_val = end_date.strip()
    if len(start_val) == 10:
        start_val = datetime.fromisoformat(start_val).replace(hour=0, minute=0, second=0, tzinfo=tz).isoformat()
    if len(end_val) == 10:
        end_val = datetime.fromisoformat(end_val).replace(hour=23, minute=59, second=59, tzinfo=tz).isoformat()

    status_code, data = _api_request(
        "GET",
        "/events",
        params={"time_min": start_val, "time_max": end_val, "timezone": tz_name},
    )
    if status_code != 200:
        return json.dumps({"status": "error", "http_status": status_code, "message": data.get("detail", data)}, indent=2)

    return json.dumps({"status": "ok", **data}, indent=2)


@mcp.tool()
def check_availability(
    start_time: str,
    end_time: str,
    timezone: str = DEFAULT_TIMEZONE,
    exclude_event_id: str = "",
) -> str:
    """Check whether a time slot is open on the Shared Google Calendar.

    If occupied, returns who holds the conflicting booking and at least 2 alternative open slots.
    """
    tz_name = timezone.strip() or DEFAULT_TIMEZONE
    body: dict[str, Any] = {"start": start_time, "end": end_time, "timezone": tz_name}
    if exclude_event_id.strip():
        body["exclude_event_id"] = exclude_event_id.strip()

    status_code, data = _api_request("POST", "/events/check-conflicts", json_body=body)
    if status_code != 200:
        return json.dumps({"status": "error", "http_status": status_code, "message": data.get("detail", data)}, indent=2)
    if data.get("conflict"):
        return _format_conflict_for_agent(data)
    return json.dumps({"status": "available", **data}, indent=2)


@mcp.tool()
def create_event(
    title: str,
    start_time: str,
    end_time: str,
    timezone: str = DEFAULT_TIMEZONE,
    description: str = "",
    allow_conflict: bool = False,
) -> str:
    """Create an event on the Shared Google Calendar with automatic cross-user conflict detection.

    Keep allow_conflict=False by default so conflicts are reported with alternative open slots first.
    Only pass allow_conflict=True if the user explicitly confirms booking an overlapping slot anyway
    (which flags the overlapping event in red on the calendar).
    """
    tz_name = timezone.strip() or DEFAULT_TIMEZONE
    status_code, data = _api_request(
        "POST",
        "/events",
        json_body={
            "title": title,
            "start": start_time,
            "end": end_time,
            "timezone": tz_name,
            "description": description,
            "allow_conflict": allow_conflict,
        },
    )
    if status_code == 201:
        return json.dumps(
            {
                "status": "created",
                "flagged_conflict": bool(data.get("has_conflict", False)),
                "message": f"Scheduled \"{data.get('title')}\" on the shared calendar.",
                "event": data,
            },
            indent=2,
        )
    if status_code == 409:
        return _format_conflict_for_agent(data)
    return json.dumps({"status": "error", "http_status": status_code, "message": data.get("detail", data)}, indent=2)


@mcp.tool()
def update_event(
    event_id: str = "",
    search_query: str = "",
    target_date: str = "",
    title: str = "",
    start_time: str = "",
    end_time: str = "",
    timezone: str = DEFAULT_TIMEZONE,
    description: str = "",
    allow_conflict: bool = False,
) -> str:
    """Edit or reschedule an existing event on the Shared Google Calendar.

    Provide either event_id OR search_query (case-insensitive title match) with optional target_date (YYYY-MM-DD).
    If only start_time is provided, preserves the event's original duration.
    """
    tz_name = timezone.strip() or DEFAULT_TIMEZONE
    resolved_id = event_id.strip()
    matched_event: Optional[dict[str, Any]] = None

    if not resolved_id:
        if not search_query.strip():
            return json.dumps({"status": "error", "message": "Provide either event_id or search_query."}, indent=2)
        code, matches, err = _search_events_by_title(search_query, target_date, tz_name)
        if err:
            return json.dumps({"status": "error", "http_status": code, "message": err}, indent=2)
        if not matches:
            return json.dumps(
                {"status": "not_found", "message": f"No event matching '{search_query}' was found."},
                indent=2,
            )
        if len(matches) > 1:
            return json.dumps(
                {
                    "status": "ambiguous",
                    "message": f"Multiple events matched '{search_query}'. Ask the user which event to update.",
                    "matches": [
                        {
                            "event_id": m.get("id"),
                            "title": m.get("title"),
                            "start": m.get("start"),
                            "end": m.get("end"),
                            "owner_name": m.get("owner_name"),
                        }
                        for m in matches
                    ],
                },
                indent=2,
            )
        matched_event = matches[0]
        resolved_id = str(matched_event["id"])

    computed_end = end_time.strip()
    if start_time.strip() and not computed_end:
        if matched_event is None:
            get_code, fetched = _api_request(
                "GET",
                f"/events/{resolved_id}",
                params={"timezone": tz_name},
            )
            if get_code == 200 and isinstance(fetched, dict):
                matched_event = fetched
        if matched_event and matched_event.get("start") and matched_event.get("end"):
            orig_start = datetime.fromisoformat(str(matched_event["start"]).replace("Z", "+00:00"))
            orig_end = datetime.fromisoformat(str(matched_event["end"]).replace("Z", "+00:00"))
            new_start_dt = datetime.fromisoformat(start_time.strip().replace("Z", "+00:00"))
            if new_start_dt.tzinfo is None:
                new_start_dt = new_start_dt.replace(tzinfo=ZoneInfo(tz_name))
            computed_end = (new_start_dt + (orig_end - orig_start)).isoformat()

    patch_body: dict[str, Any] = {"timezone": tz_name, "allow_conflict": allow_conflict}
    if title.strip():
        patch_body["title"] = title.strip()
    if start_time.strip():
        patch_body["start"] = start_time.strip()
    if computed_end:
        patch_body["end"] = computed_end
    if description:
        patch_body["description"] = description

    status_code, data = _api_request("PATCH", f"/events/{resolved_id}", json_body=patch_body)
    if status_code == 200:
        return json.dumps(
            {
                "status": "updated",
                "flagged_conflict": bool(data.get("has_conflict", False)),
                "message": f"Updated \"{data.get('title')}\" on the shared calendar.",
                "event": data,
            },
            indent=2,
        )
    if status_code == 403:
        return json.dumps({"status": "forbidden", "message": data.get("detail", "Only the event owner can edit this event.")}, indent=2)
    if status_code == 409:
        return _format_conflict_for_agent(data)
    return json.dumps({"status": "error", "http_status": status_code, "message": data.get("detail", data)}, indent=2)


@mcp.tool()
def delete_event(
    event_id: str = "",
    search_query: str = "",
    target_date: str = "",
    timezone: str = DEFAULT_TIMEZONE,
) -> str:
    """Cancel / delete an event from the Shared Google Calendar by event_id or title search_query."""
    tz_name = timezone.strip() or DEFAULT_TIMEZONE
    resolved_id = event_id.strip()

    if not resolved_id:
        if not search_query.strip():
            return json.dumps({"status": "error", "message": "Provide either event_id or search_query."}, indent=2)
        code, matches, err = _search_events_by_title(search_query, target_date, tz_name)
        if err:
            return json.dumps({"status": "error", "http_status": code, "message": err}, indent=2)
        if not matches:
            return json.dumps(
                {"status": "not_found", "message": f"No event matching '{search_query}' was found."},
                indent=2,
            )
        if len(matches) > 1:
            return json.dumps(
                {
                    "status": "ambiguous",
                    "message": f"Multiple events matched '{search_query}'. Ask the user which event to cancel.",
                    "matches": [
                        {
                            "event_id": m.get("id"),
                            "title": m.get("title"),
                            "start": m.get("start"),
                            "end": m.get("end"),
                            "owner_name": m.get("owner_name"),
                        }
                        for m in matches
                    ],
                },
                indent=2,
            )
        resolved_id = str(matches[0]["id"])

    status_code, data = _api_request("DELETE", f"/events/{resolved_id}")
    if status_code == 200:
        return json.dumps({"status": "deleted", **data}, indent=2)
    if status_code == 403:
        return json.dumps({"status": "forbidden", "message": data.get("detail", "Only the event owner can delete this event.")}, indent=2)
    return json.dumps({"status": "error", "http_status": status_code, "message": data.get("detail", data)}, indent=2)


if __name__ == "__main__":
    mcp.run(transport="stdio")
