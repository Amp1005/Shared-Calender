"""Local stdio MCP Server for Claude Desktop connecting to the Shared Google Calendar Backend API.

Optimized for BOTH Claude Desktop Voice Mode / Voice Dictation (Win + H) and text chat:
  - Resolves common spoken timezone names & abbreviations (e.g. 'IST', 'UTC', 'EST', 'PST').
  - Supports optional `end_time` with `duration_minutes` (defaults to 60 min) for natural voice booking.
  - Returns concise `spoken_summary` fields alongside structured JSON so Voice Mode responds clearly.
  - Attaches MCP ToolAnnotations (`readOnlyHint`, `destructiveHint`) for smooth permission handling.
  - Reuses a persistent pooled HTTP client to keep multi-turn voice conversations snappy.

Configuration (via environment variables — never hardcode secrets):
  - BACKEND_API_URL: HTTPS/HTTP base URL of the FastAPI backend
  - MCP_API_KEY: User-scoped Bearer API key mapped to User A or User B on the backend
  - DEFAULT_TIMEZONE: Default IANA timezone (e.g. Asia/Kolkata)
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta
from typing import Any, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

load_dotenv()

_raw_backend_url = os.getenv("BACKEND_API_URL", "http://127.0.0.1:8001").rstrip("/")
# Avoid Windows IPv6 ::1 lookup penalty when talking to local uvicorn bound on IPv4 127.0.0.1
BACKEND_API_URL = _raw_backend_url.replace("http://localhost:", "http://127.0.0.1:")
MCP_API_KEY = os.getenv("MCP_API_KEY", "").strip()
DEFAULT_TIMEZONE = os.getenv("DEFAULT_TIMEZONE", "Asia/Kolkata").strip() or "Asia/Kolkata"
MCP_USER_LABEL = os.getenv("MCP_USER_LABEL", "").strip()

TIMEZONE_ALIASES: dict[str, str] = {
    "IST": "Asia/Kolkata",
    "INDIA": "Asia/Kolkata",
    "INDIA STANDARD TIME": "Asia/Kolkata",
    "UTC": "UTC",
    "GMT": "UTC",
    "EST": "America/New_York",
    "EDT": "America/New_York",
    "ET": "America/New_York",
    "CST": "America/Chicago",
    "CDT": "America/Chicago",
    "MST": "America/Denver",
    "MDT": "America/Denver",
    "PST": "America/Los_Angeles",
    "PDT": "America/Los_Angeles",
    "PT": "America/Los_Angeles",
    "BST": "Europe/London",
    "UK": "Europe/London",
    "CET": "Europe/Berlin",
    "SGT": "Asia/Singapore",
    "JST": "Asia/Tokyo",
    "AEST": "Australia/Sydney",
}

mcp = FastMCP("shared-google-calendar")

# Persistent pooled HTTP client so multi-turn voice calls reuse TCP/TLS connections
_http_client: Optional[httpx.Client] = None


def _resolve_tz(tz_raw: str) -> tuple[str, ZoneInfo]:
    cleaned = (tz_raw or DEFAULT_TIMEZONE).strip()
    canonical = TIMEZONE_ALIASES.get(cleaned.upper(), cleaned)
    try:
        return canonical, ZoneInfo(canonical)
    except ZoneInfoNotFoundError:
        return "Asia/Kolkata", ZoneInfo("Asia/Kolkata")


def _parse_dt(dt_str: str, tz_name: str) -> datetime:
    canonical, tz = _resolve_tz(tz_name)
    _ = canonical
    cleaned = dt_str.strip()
    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"
    dt = datetime.fromisoformat(cleaned)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=tz)
    return dt


def _format_human_range(start_iso: str, end_iso: str, tz_name: str) -> str:
    canonical, tz = _resolve_tz(tz_name)
    s = _parse_dt(start_iso, canonical).astimezone(tz)
    e = _parse_dt(end_iso, canonical).astimezone(tz)
    tz_short = "IST" if canonical == "Asia/Kolkata" else (s.tzname() or canonical)
    s_12 = s.strftime("%I:%M %p").lstrip("0")
    e_12 = e.strftime("%I:%M %p").lstrip("0")
    day = s.strftime("%A, %B %d").replace(" 0", " ")
    return f"{day} from {s_12} to {e_12} {tz_short}"


def _get_http_client() -> httpx.Client:
    global _http_client
    if _http_client is None or _http_client.is_closed:
        _http_client = httpx.Client(
            timeout=httpx.Timeout(connect=10.0, read=45.0, write=15.0, pool=10.0),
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
    try:
        resp = client.request(
            method=method,
            url=url,
            headers=_headers(),
            params=params,
            json=json_body,
        )
    except httpx.RequestError as exc:
        return 503, {
            "detail": (
                f"Cannot reach calendar backend at {BACKEND_API_URL}. "
                f"Make sure the FastAPI backend is running. ({exc})"
            )
        }
    try:
        data = resp.json()
    except Exception:
        data = {"detail": resp.text}
    return resp.status_code, data


def _format_conflict_for_agent(conflict_data: dict[str, Any]) -> str:
    conflicts = conflict_data.get("conflicts", [])
    alternatives = conflict_data.get("alternatives", [])

    first_owner = conflicts[0].get("owner_name", "another team member") if conflicts else "another team member"
    first_title = conflicts[0].get("title", "an existing meeting") if conflicts else "an existing meeting"
    first_range = conflicts[0].get("formatted_range", "") if conflicts else ""

    alt_labels = [str(a.get("label", "")) for a in alternatives[:3] if a.get("label")]
    alt_spoken = ", or ".join(alt_labels) if alt_labels else "no open slots remaining today"

    spoken = (
        f"There is a scheduling conflict. That time overlaps with {first_owner}'s booking, "
        f"{first_title}, from {first_range}. "
        f"Available alternative slots are: {alt_spoken}. "
        f"Which slot would you like me to book instead?"
    )

    payload = {
        "status": "conflict",
        "spoken_summary": spoken,
        "message": conflict_data.get("message", "The requested time slot has a scheduling conflict."),
        "working_hours": conflict_data.get("working_hours", "09:00–18:00 Asia/Kolkata"),
        "conflicts": conflicts,
        "alternatives": alternatives,
        "instruction": (
            "Tell the user clearly who booked the overlapping slot and its exact time range, "
            "read out the available alternative time slots returned above, and ask which alternative "
            "they want to book in the next turn."
        ),
    }
    return json.dumps(payload, indent=2)


def _search_events_by_title(
    search_query: str,
    target_date: str = "",
    tz_name: str = DEFAULT_TIMEZONE,
) -> tuple[int, list[dict[str, Any]], Optional[str]]:
    canonical_tz, tz = _resolve_tz(tz_name)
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
            "timezone": canonical_tz,
        },
    )
    if status_code != 200:
        return status_code, [], str(data.get("detail", "Failed to fetch events from backend."))

    needle = search_query.strip().lower()
    matches = [ev for ev in data.get("events", []) if needle in str(ev.get("title", "")).lower()]
    return 200, matches, None


@mcp.tool(
    annotations=ToolAnnotations(
        title="Get Current Date & Time",
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    )
)
def get_current_time(timezone: str = DEFAULT_TIMEZONE) -> str:
    """Return the current date, day of week, and time in the requested timezone (default IST).

    Always call this first when resolving relative voice commands like 'today', 'tomorrow',
    or 'this Friday'.
    """
    canonical_tz, tz = _resolve_tz(timezone)
    now = datetime.now(tz)
    user_info: dict[str, Any] = {}
    if MCP_USER_LABEL:
        user_info["label"] = MCP_USER_LABEL
    try:
        code, me = _api_request("GET", "/auth/me")
        if code == 200:
            user_info = {"name": me.get("name"), "email": me.get("email")}
    except Exception:
        pass

    time_12h = now.strftime("%I:%M %p").lstrip("0")
    tz_short = "IST" if canonical_tz == "Asia/Kolkata" else (now.tzname() or canonical_tz)
    return json.dumps(
        {
            "status": "ok",
            "spoken_summary": f"It is currently {now.strftime('%A, %B %d, %Y')} at {time_12h} {tz_short}.",
            "timezone": canonical_tz,
            "current_iso": now.isoformat(),
            "date": now.strftime("%Y-%m-%d"),
            "day_of_week": now.strftime("%A"),
            "time_12h": time_12h,
            "authenticated_user": user_info,
        },
        indent=2,
    )


@mcp.tool(
    annotations=ToolAnnotations(
        title="List Shared Calendar Events",
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    )
)
def list_events(
    start_date: str,
    end_date: str,
    timezone: str = DEFAULT_TIMEZONE,
) -> str:
    """List events on the Shared Google Calendar between start_date and end_date (YYYY-MM-DD or ISO-8601)."""
    canonical_tz, tz = _resolve_tz(timezone)

    start_val = start_date.strip()
    end_val = end_date.strip()
    if len(start_val) == 10:
        start_val = datetime.fromisoformat(start_val).replace(hour=0, minute=0, second=0, tzinfo=tz).isoformat()
    if len(end_val) == 10:
        end_val = datetime.fromisoformat(end_val).replace(hour=23, minute=59, second=59, tzinfo=tz).isoformat()

    status_code, data = _api_request(
        "GET",
        "/events",
        params={"time_min": start_val, "time_max": end_val, "timezone": canonical_tz},
    )
    if status_code != 200:
        return json.dumps({"status": "error", "http_status": status_code, "message": data.get("detail", data)}, indent=2)

    events = data.get("events", [])
    spoken = (
        f"There are {len(events)} events scheduled in that range."
        if events
        else "There are no events scheduled in that date range."
    )
    return json.dumps({"status": "ok", "spoken_summary": spoken, **data}, indent=2)


@mcp.tool(
    annotations=ToolAnnotations(
        title="Check Slot Availability",
        readOnlyHint=True,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    )
)
def check_availability(
    start_time: str,
    end_time: str = "",
    timezone: str = DEFAULT_TIMEZONE,
    duration_minutes: int = 60,
    exclude_event_id: str = "",
) -> str:
    """Check whether a time slot is open on the Shared Google Calendar.

    If occupied, returns who holds the conflicting booking and at least 2 alternative open slots.
    If end_time is omitted, duration_minutes (default 60) is used.
    """
    canonical_tz, _ = _resolve_tz(timezone)
    resolved_end = end_time.strip()
    if not resolved_end:
        s_dt = _parse_dt(start_time, canonical_tz)
        resolved_end = (s_dt + timedelta(minutes=max(duration_minutes, 15))).isoformat()

    body: dict[str, Any] = {"start": start_time, "end": resolved_end, "timezone": canonical_tz}
    if exclude_event_id.strip():
        body["exclude_event_id"] = exclude_event_id.strip()

    status_code, data = _api_request("POST", "/events/check-conflicts", json_body=body)
    if status_code != 200:
        return json.dumps({"status": "error", "http_status": status_code, "message": data.get("detail", data)}, indent=2)
    if data.get("conflict"):
        return _format_conflict_for_agent(data)
    return json.dumps(
        {
            "status": "available",
            "spoken_summary": f"That slot ({_format_human_range(start_time, resolved_end, canonical_tz)}) is open.",
            **data,
        },
        indent=2,
    )


@mcp.tool(
    annotations=ToolAnnotations(
        title="Schedule Shared Calendar Event",
        readOnlyHint=False,
        destructiveHint=False,
        idempotentHint=False,
        openWorldHint=False,
    )
)
def create_event(
    title: str,
    start_time: str,
    end_time: str = "",
    timezone: str = DEFAULT_TIMEZONE,
    description: str = "",
    duration_minutes: int = 60,
    allow_conflict: bool = False,
) -> str:
    """Create an event on the Shared Google Calendar with automatic cross-user conflict detection.

    If end_time is omitted, duration_minutes (default 60) is added to start_time automatically.
    Keep allow_conflict=False by default so conflicts are reported with alternative open slots first.
    Only pass allow_conflict=True if the user explicitly confirms booking an overlapping slot anyway.
    """
    canonical_tz, _ = _resolve_tz(timezone)
    resolved_end = end_time.strip()
    if not resolved_end:
        s_dt = _parse_dt(start_time, canonical_tz)
        resolved_end = (s_dt + timedelta(minutes=max(duration_minutes, 15))).isoformat()

    status_code, data = _api_request(
        "POST",
        "/events",
        json_body={
            "title": title,
            "start": start_time,
            "end": resolved_end,
            "timezone": canonical_tz,
            "description": description,
            "allow_conflict": allow_conflict,
        },
    )
    if status_code == 201:
        when = _format_human_range(str(data.get("start", start_time)), str(data.get("end", resolved_end)), canonical_tz)
        owner = data.get("owner_name", "you")
        flagged = bool(data.get("has_conflict", False))
        spoken = (
            f"Booked {data.get('title')} for {owner} on {when}, flagged as an overlapping meeting in red."
            if flagged
            else f"Done! I scheduled {data.get('title')} for {owner} on {when}."
        )
        return json.dumps(
            {
                "status": "created",
                "flagged_conflict": flagged,
                "spoken_summary": spoken,
                "message": spoken,
                "event": data,
            },
            indent=2,
        )
    if status_code == 409:
        return _format_conflict_for_agent(data)
    return json.dumps({"status": "error", "http_status": status_code, "message": data.get("detail", data)}, indent=2)


@mcp.tool(
    annotations=ToolAnnotations(
        title="Edit or Reschedule Event",
        readOnlyHint=False,
        destructiveHint=False,
        idempotentHint=True,
        openWorldHint=False,
    )
)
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
    If only start_time is provided, preserves the event's original duration automatically.
    """
    canonical_tz, tz = _resolve_tz(timezone)
    resolved_id = event_id.strip()
    matched_event: Optional[dict[str, Any]] = None

    if not resolved_id:
        if not search_query.strip():
            return json.dumps({"status": "error", "message": "Provide either event_id or search_query."}, indent=2)
        code, matches, err = _search_events_by_title(search_query, target_date, canonical_tz)
        if err:
            return json.dumps({"status": "error", "http_status": code, "message": err}, indent=2)
        if not matches:
            return json.dumps(
                {
                    "status": "not_found",
                    "spoken_summary": f"I couldn't find any event matching {search_query} on the shared calendar.",
                    "message": f"No event matching '{search_query}' was found.",
                },
                indent=2,
            )
        if len(matches) > 1:
            return json.dumps(
                {
                    "status": "ambiguous",
                    "spoken_summary": f"I found {len(matches)} events matching {search_query}. Which one would you like to move?",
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
                params={"timezone": canonical_tz},
            )
            if get_code == 200 and isinstance(fetched, dict):
                matched_event = fetched
        if matched_event and matched_event.get("start") and matched_event.get("end"):
            orig_start = _parse_dt(str(matched_event["start"]), canonical_tz)
            orig_end = _parse_dt(str(matched_event["end"]), canonical_tz)
            new_start_dt = _parse_dt(start_time.strip(), canonical_tz)
            if new_start_dt.tzinfo is None:
                new_start_dt = new_start_dt.replace(tzinfo=tz)
            computed_end = (new_start_dt + (orig_end - orig_start)).isoformat()

    patch_body: dict[str, Any] = {"timezone": canonical_tz, "allow_conflict": allow_conflict}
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
        when = _format_human_range(str(data.get("start", "")), str(data.get("end", "")), canonical_tz)
        spoken = f"Updated {data.get('title')} to {when}."
        return json.dumps(
            {
                "status": "updated",
                "flagged_conflict": bool(data.get("has_conflict", False)),
                "spoken_summary": spoken,
                "message": spoken,
                "event": data,
            },
            indent=2,
        )
    if status_code == 403:
        msg = str(data.get("detail", "Only the event owner can edit this event."))
        return json.dumps({"status": "forbidden", "spoken_summary": msg, "message": msg}, indent=2)
    if status_code == 409:
        return _format_conflict_for_agent(data)
    return json.dumps({"status": "error", "http_status": status_code, "message": data.get("detail", data)}, indent=2)


@mcp.tool(
    annotations=ToolAnnotations(
        title="Cancel Shared Calendar Event",
        readOnlyHint=False,
        destructiveHint=True,
        idempotentHint=True,
        openWorldHint=False,
    )
)
def delete_event(
    event_id: str = "",
    search_query: str = "",
    target_date: str = "",
    timezone: str = DEFAULT_TIMEZONE,
) -> str:
    """Cancel / delete an event from the Shared Google Calendar by event_id or title search_query."""
    canonical_tz, _ = _resolve_tz(timezone)
    resolved_id = event_id.strip()

    if not resolved_id:
        if not search_query.strip():
            return json.dumps({"status": "error", "message": "Provide either event_id or search_query."}, indent=2)
        code, matches, err = _search_events_by_title(search_query, target_date, canonical_tz)
        if err:
            return json.dumps({"status": "error", "http_status": code, "message": err}, indent=2)
        if not matches:
            return json.dumps(
                {
                    "status": "not_found",
                    "spoken_summary": f"I couldn't find any event matching {search_query} to cancel.",
                    "message": f"No event matching '{search_query}' was found.",
                },
                indent=2,
            )
        if len(matches) > 1:
            return json.dumps(
                {
                    "status": "ambiguous",
                    "spoken_summary": f"I found {len(matches)} events matching {search_query}. Which one should I cancel?",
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
        spoken = f"Cancelled {data.get('title') or 'the meeting'} from the shared calendar."
        return json.dumps({"status": "deleted", "spoken_summary": spoken, **data}, indent=2)
    if status_code == 403:
        msg = str(data.get("detail", "Only the event owner can cancel this event."))
        return json.dumps({"status": "forbidden", "spoken_summary": msg, "message": msg}, indent=2)
    return json.dumps({"status": "error", "http_status": status_code, "message": data.get("detail", data)}, indent=2)


if __name__ == "__main__":
    mcp.run(transport="stdio")
