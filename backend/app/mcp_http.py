from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional

from fastapi import APIRouter, HTTPException, Query, Request, Response, status
from fastapi.responses import JSONResponse

from app.auth import authenticate_bearer_token
from app.config import Settings, get_settings
from app.conflict_engine import format_time_range, parse_iso_datetime, resolve_timezone
from app.models import (
    CalendarEvent,
    ConflictCheckRequest,
    ConflictDetailResponse,
    EventCreateRequest,
    EventUpdateRequest,
    UserIdentity,
)
from app.service import (
    CalendarService,
    EventConflictError,
    EventNotFoundError,
    EventPermissionError,
)

MCP_PROTOCOL_VERSION = "2025-03-26"
SERVER_INFO = {
    "name": "shared-google-calendar-mcp",
    "version": "1.0.0",
}

MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "get_current_time",
        "description": (
            "Get the current date, day of week, and time in the requested IANA timezone "
            "(default Asia/Kolkata / IST). Always call this before resolving relative voice "
            "phrases like 'today', 'tomorrow', or 'next Monday'."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "timezone": {
                    "type": "string",
                    "description": "IANA timezone name such as 'Asia/Kolkata' or 'UTC'.",
                    "default": "Asia/Kolkata",
                }
            },
        },
    },
    {
        "name": "list_events",
        "description": (
            "List events on the Shared Google Calendar between start_date and end_date "
            "(ISO-8601 date or datetime). Returns event IDs, titles, start/end times, and who booked each slot."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "start_date": {
                    "type": "string",
                    "description": "Start of range (YYYY-MM-DD or ISO-8601 datetime).",
                },
                "end_date": {
                    "type": "string",
                    "description": "End of range (YYYY-MM-DD or ISO-8601 datetime).",
                },
                "timezone": {
                    "type": "string",
                    "description": "IANA timezone for returned timestamps (default Asia/Kolkata).",
                    "default": "Asia/Kolkata",
                },
            },
            "required": ["start_date", "end_date"],
        },
    },
    {
        "name": "check_availability",
        "description": (
            "Check whether a proposed time range is available on the Shared Google Calendar. "
            "If busy, identifies who holds the conflicting slot and returns at least 2 alternative open slots."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "start_time": {
                    "type": "string",
                    "description": "Proposed start datetime in ISO-8601 (e.g. '2026-12-06T14:00:00+05:30').",
                },
                "end_time": {
                    "type": "string",
                    "description": "Proposed end datetime in ISO-8601 (e.g. '2026-12-06T15:00:00+05:30').",
                },
                "timezone": {
                    "type": "string",
                    "description": "IANA timezone (default Asia/Kolkata).",
                    "default": "Asia/Kolkata",
                },
                "exclude_event_id": {
                    "type": "string",
                    "description": "Optional event ID to exclude when checking availability for a reschedule.",
                },
            },
            "required": ["start_time", "end_time"],
        },
    },
    {
        "name": "create_event",
        "description": (
            "Create a new event on the Shared Google Calendar. Automatically enforces cross-user "
            "conflict detection. If there is a conflict, returns who holds the conflicting slot "
            "and at least 2 alternative open time slots on the same day."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Event title / summary."},
                "start_time": {
                    "type": "string",
                    "description": "Event start in ISO-8601 (e.g. '2026-12-06T15:00:00+05:30').",
                },
                "end_time": {
                    "type": "string",
                    "description": "Event end in ISO-8601 (optional; if omitted, duration_minutes is added to start_time).",
                },
                "duration_minutes": {
                    "type": "integer",
                    "description": "Fallback duration in minutes if end_time is omitted (default 60).",
                    "default": 60,
                },
                "timezone": {
                    "type": "string",
                    "description": "IANA timezone or alias such as 'Asia/Kolkata' or 'IST' (default Asia/Kolkata).",
                    "default": "Asia/Kolkata",
                },
                "description": {
                    "type": "string",
                    "description": "Optional notes or meeting agenda.",
                    "default": "",
                },
                "allow_conflict": {
                    "type": "boolean",
                    "description": "Default false. Only set true if the user explicitly asks to book an overlapping slot anyway (flagged as a conflict in red).",
                    "default": False,
                },
            },
            "required": ["title", "start_time"],
        },
    },
    {
        "name": "update_event",
        "description": (
            "Edit or reschedule an existing event on the Shared Google Calendar. Identify the event "
            "by event_id OR by search_query (title match) plus optional target_date (YYYY-MM-DD). "
            "If the new time conflicts with another booking, returns conflict owner details and alternative slots."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "event_id": {"type": "string", "description": "Google Calendar event ID (optional if search_query given)."},
                "search_query": {"type": "string", "description": "Case-insensitive title substring to find the event."},
                "target_date": {"type": "string", "description": "Optional YYYY-MM-DD date to narrow event search."},
                "title": {"type": "string", "description": "New event title (optional)."},
                "start_time": {"type": "string", "description": "New ISO-8601 start time (optional)."},
                "end_time": {"type": "string", "description": "New ISO-8601 end time (optional)."},
                "timezone": {"type": "string", "description": "IANA timezone (default Asia/Kolkata).", "default": "Asia/Kolkata"},
                "description": {"type": "string", "description": "Updated description or agenda (optional)."},
                "allow_conflict": {
                    "type": "boolean",
                    "description": "Default false. Only set true if the user explicitly confirms moving into an overlapping slot anyway.",
                    "default": False,
                },
            },
        },
    },
    {
        "name": "delete_event",
        "description": (
            "Remove/cancel an event from the Shared Google Calendar. Identify the event by event_id "
            "OR by search_query (title substring) plus optional target_date (YYYY-MM-DD)."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "event_id": {"type": "string", "description": "Google Calendar event ID (optional if search_query given)."},
                "search_query": {"type": "string", "description": "Case-insensitive title substring to locate the event."},
                "target_date": {"type": "string", "description": "Optional YYYY-MM-DD date to narrow event search."},
                "timezone": {"type": "string", "description": "IANA timezone (default Asia/Kolkata).", "default": "Asia/Kolkata"},
            },
        },
    },
]


def _format_conflict_payload(detail: ConflictDetailResponse) -> dict[str, Any]:
    return {
        "status": "conflict",
        "message": detail.message,
        "working_hours": detail.working_hours,
        "conflicts": [c.model_dump() for c in detail.conflicts],
        "alternatives": [a.model_dump() for a in detail.alternatives],
        "instruction": (
            "Inform the user clearly who booked the overlapping slot and its exact time range, "
            "then list the available alternative slots above and ask which one they would like to book."
        ),
    }


def _find_matching_events(
    service: CalendarService,
    user: UserIdentity,
    search_query: str,
    target_date: Optional[str],
    tz_name: str,
) -> list[CalendarEvent]:
    canonical_tz, tz = resolve_timezone(tz_name)
    if target_date:
        day_start = parse_iso_datetime(target_date, canonical_tz).astimezone(tz).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        day_end = day_start + timedelta(days=1)
    else:
        now = datetime.now(tz)
        day_start = (now - timedelta(days=7)).replace(hour=0, minute=0, second=0, microsecond=0)
        day_end = (now + timedelta(days=30)).replace(hour=23, minute=59, second=59, microsecond=0)

    listing = service.list_events(
        user=user,
        time_min=day_start.isoformat(),
        time_max=day_end.isoformat(),
        tz_name=canonical_tz,
    )
    needle = search_query.strip().lower()
    return [ev for ev in listing.events if needle in ev.title.lower()]


def _execute_tool(
    name: str,
    args: dict[str, Any],
    user: UserIdentity,
    service: CalendarService,
    settings: Settings,
) -> dict[str, Any]:
    tz_name = str(args.get("timezone") or settings.default_timezone)

    if name == "get_current_time":
        canonical_tz, tz = resolve_timezone(tz_name, settings.default_timezone)
        now = datetime.now(tz)
        return {
            "status": "ok",
            "timezone": canonical_tz,
            "current_iso": now.isoformat(),
            "date": now.strftime("%Y-%m-%d"),
            "day_of_week": now.strftime("%A"),
            "time_12h": now.strftime("%I:%M %p").lstrip("0"),
            "authenticated_user": {"name": user.name, "email": user.email},
        }

    if name == "list_events":
        start_raw = str(args.get("start_date", "")).strip()
        end_raw = str(args.get("end_date", "")).strip()
        if not start_raw or not end_raw:
            raise ValueError("Both start_date and end_date are required.")
        canonical_tz, tz = resolve_timezone(tz_name, settings.default_timezone)
        start_dt = parse_iso_datetime(start_raw, canonical_tz)
        end_dt = parse_iso_datetime(end_raw, canonical_tz)
        # If end_date was date-only (YYYY-MM-DD), make it inclusive of the whole day
        if len(end_raw) == 10:
            end_dt = end_dt.astimezone(tz).replace(hour=23, minute=59, second=59)

        listing = service.list_events(
            user=user,
            time_min=start_dt.isoformat(),
            time_max=end_dt.isoformat(),
            tz_name=canonical_tz,
        )
        return {
            "status": "ok",
            "timezone": listing.timezone,
            "count": listing.count,
            "events": [
                {
                    "event_id": ev.id,
                    "title": ev.title,
                    "start": ev.start,
                    "end": ev.end,
                    "formatted_range": format_time_range(
                        parse_iso_datetime(ev.start, canonical_tz),
                        parse_iso_datetime(ev.end, canonical_tz),
                        canonical_tz,
                        include_date=True,
                    ),
                    "owner_name": ev.owner_name,
                    "owner_email": ev.owner_email,
                    "description": ev.description,
                    "source": ev.source,
                    "has_conflict": ev.has_conflict,
                    "conflict_with": ev.conflict_with,
                }
                for ev in listing.events
            ],
        }

    if name == "check_availability":
        req = ConflictCheckRequest(
            start=str(args["start_time"]),
            end=str(args["end_time"]),
            timezone=tz_name,
            exclude_event_id=args.get("exclude_event_id") or None,
        )
        result = service.check_conflicts(user, req)
        if result.conflict:
            return _format_conflict_payload(result)
        return {
            "status": "available",
            "message": result.message,
            "requested_start": result.requested_start,
            "requested_end": result.requested_end,
            "timezone": result.timezone,
        }

    if name == "create_event":
        start_raw = str(args["start_time"])
        end_raw = str(args.get("end_time") or "").strip()
        if not end_raw:
            dur = max(int(args.get("duration_minutes") or 60), 15)
            end_raw = (parse_iso_datetime(start_raw, tz_name) + timedelta(minutes=dur)).isoformat()

        req = EventCreateRequest(
            title=str(args["title"]),
            start=start_raw,
            end=end_raw,
            timezone=tz_name,
            description=str(args.get("description") or ""),
            allow_conflict=bool(args.get("allow_conflict", False)),
        )
        try:
            created = service.create_event(user, req)
            msg = (
                f"Scheduled \"{created.title}\" for {user.name} (flagged as overlapping conflict)."
                if created.has_conflict
                else f"Scheduled \"{created.title}\" for {user.name}."
            )
            return {
                "status": "created",
                "flagged_conflict": created.has_conflict,
                "message": msg,
                "event": created.model_dump(),
            }
        except EventConflictError as exc:
            return _format_conflict_payload(exc.detail)

    if name == "update_event":
        event_id = str(args.get("event_id") or "").strip()
        search_query = str(args.get("search_query") or "").strip()
        target_date = str(args.get("target_date") or "").strip() or None

        if not event_id:
            if not search_query:
                raise ValueError("Provide either event_id or search_query to identify the event.")
            matches = _find_matching_events(service, user, search_query, target_date, tz_name)
            if not matches:
                return {
                    "status": "not_found",
                    "message": f"No event matching '{search_query}' was found on the shared calendar.",
                }
            if len(matches) > 1:
                return {
                    "status": "ambiguous",
                    "message": f"Multiple events matched '{search_query}'. Ask the user which one to update.",
                    "matches": [
                        {
                            "event_id": m.id,
                            "title": m.title,
                            "start": m.start,
                            "end": m.end,
                            "owner_name": m.owner_name,
                        }
                        for m in matches
                    ],
                }
            event_id = matches[0].id

        # If user provides a new start_time without end_time, preserve original duration
        new_start = args.get("start_time") or None
        new_end = args.get("end_time") or None
        if new_start and not new_end:
            existing = service.gateway.get_event(user, event_id, tz_name)
            if existing is not None:
                orig_dur = parse_iso_datetime(existing.end, tz_name) - parse_iso_datetime(existing.start, tz_name)
                parsed_new_start = parse_iso_datetime(str(new_start), tz_name)
                new_end = (parsed_new_start + orig_dur).isoformat()

        req = EventUpdateRequest(
            title=args.get("title") or None,
            start=str(new_start) if new_start else None,
            end=str(new_end) if new_end else None,
            timezone=tz_name,
            description=args.get("description") if "description" in args else None,
            allow_conflict=bool(args.get("allow_conflict", False)),
        )
        try:
            updated = service.update_event(user, event_id, req)
            return {
                "status": "updated",
                "flagged_conflict": updated.has_conflict,
                "message": f"Updated \"{updated.title}\" on the shared calendar.",
                "event": updated.model_dump(),
            }
        except EventConflictError as exc:
            return _format_conflict_payload(exc.detail)
        except EventPermissionError as exc:
            return {"status": "forbidden", "message": str(exc)}
        except EventNotFoundError as exc:
            return {"status": "not_found", "message": str(exc)}

    if name == "delete_event":
        event_id = str(args.get("event_id") or "").strip()
        search_query = str(args.get("search_query") or "").strip()
        target_date = str(args.get("target_date") or "").strip() or None

        if not event_id:
            if not search_query:
                raise ValueError("Provide either event_id or search_query to identify the event.")
            matches = _find_matching_events(service, user, search_query, target_date, tz_name)
            if not matches:
                return {
                    "status": "not_found",
                    "message": f"No event matching '{search_query}' was found on the shared calendar.",
                }
            if len(matches) > 1:
                return {
                    "status": "ambiguous",
                    "message": f"Multiple events matched '{search_query}'. Ask the user which one to cancel.",
                    "matches": [
                        {
                            "event_id": m.id,
                            "title": m.title,
                            "start": m.start,
                            "end": m.end,
                            "owner_name": m.owner_name,
                        }
                        for m in matches
                    ],
                }
            event_id = matches[0].id

        try:
            res = service.delete_event(user, event_id)
            return {"status": "deleted", "event_id": res.event_id, "title": res.title, "message": res.message}
        except EventPermissionError as exc:
            return {"status": "forbidden", "message": str(exc)}
        except EventNotFoundError as exc:
            return {"status": "not_found", "message": str(exc)}

    raise ValueError(f"Unknown MCP tool: '{name}'")


def _jsonrpc_error(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": code, "message": message},
    }


def _jsonrpc_result(req_id: Any, result: Any) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "result": result,
    }


def build_mcp_router(service_factory: Callable[[], CalendarService]) -> APIRouter:
    """Create a stateless Streamable HTTP MCP router (/mcp) safe for Vercel Serverless Functions."""
    router = APIRouter(tags=["MCP Streamable HTTP"])

    async def _resolve_mcp_user(request: Request, api_key: Optional[str]) -> UserIdentity:
        token: Optional[str] = None
        auth_header = request.headers.get("authorization", "")
        if auth_header.lower().startswith("bearer "):
            token = auth_header[7:].strip()
        elif request.headers.get("x-api-key"):
            token = request.headers["x-api-key"].strip()
        elif api_key:
            token = api_key.strip()

        if not token:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="MCP endpoint requires Authorization: Bearer <MCP_API_KEY> (or X-API-Key header).",
            )
        return await authenticate_bearer_token(token, get_settings())

    def _handle_rpc_message(
        msg: dict[str, Any],
        user: UserIdentity,
        service: CalendarService,
        settings: Settings,
    ) -> Optional[dict[str, Any]]:
        method = msg.get("method")
        req_id = msg.get("id")
        params = msg.get("params") or {}

        # Notifications have no id and require no JSON-RPC response body
        if method == "notifications/initialized" or (isinstance(method, str) and method.startswith("notifications/")):
            return None

        if method == "initialize":
            client_version = params.get("protocolVersion") or MCP_PROTOCOL_VERSION
            return _jsonrpc_result(
                req_id,
                {
                    "protocolVersion": client_version,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": SERVER_INFO,
                },
            )

        if method == "ping":
            return _jsonrpc_result(req_id, {})

        if method == "tools/list":
            return _jsonrpc_result(req_id, {"tools": MCP_TOOLS})

        if method == "tools/call":
            tool_name = str(params.get("name") or "")
            tool_args = params.get("arguments") or {}
            if not isinstance(tool_args, dict):
                return _jsonrpc_error(req_id, -32602, "Tool arguments must be a JSON object.")
            try:
                output = _execute_tool(tool_name, tool_args, user, service, settings)
                return _jsonrpc_result(
                    req_id,
                    {
                        "content": [{"type": "text", "text": json.dumps(output, indent=2)}],
                        "structuredContent": output,
                        "isError": False,
                    },
                )
            except (ValueError, KeyError) as exc:
                return _jsonrpc_result(
                    req_id,
                    {
                        "content": [{"type": "text", "text": json.dumps({"status": "error", "message": str(exc)})}],
                        "isError": True,
                    },
                )
            except PermissionError as exc:
                return _jsonrpc_result(
                    req_id,
                    {
                        "content": [{"type": "text", "text": json.dumps({"status": "auth_error", "message": str(exc)})}],
                        "isError": True,
                    },
                )
            except Exception as exc:
                return _jsonrpc_result(
                    req_id,
                    {
                        "content": [{"type": "text", "text": json.dumps({"status": "error", "message": str(exc)})}],
                        "isError": True,
                    },
                )

        return _jsonrpc_error(req_id, -32601, f"Method not found: {method}")

    @router.post("/mcp")
    async def mcp_post(
        request: Request,
        api_key: Optional[str] = Query(default=None),
    ) -> Response:
        user = await _resolve_mcp_user(request, api_key)
        try:
            body = await request.json()
        except Exception:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=_jsonrpc_error(None, -32700, "Invalid JSON payload."),
            )

        settings = get_settings()
        service = service_factory()

        if isinstance(body, list):
            responses = []
            for item in body:
                if isinstance(item, dict):
                    res = _handle_rpc_message(item, user, service, settings)
                    if res is not None:
                        responses.append(res)
            if not responses:
                return Response(status_code=status.HTTP_202_ACCEPTED)
            return JSONResponse(content=responses)

        if not isinstance(body, dict):
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content=_jsonrpc_error(None, -32600, "Invalid JSON-RPC request."),
            )

        res = _handle_rpc_message(body, user, service, settings)
        if res is None:
            return Response(status_code=status.HTTP_202_ACCEPTED)
        return JSONResponse(content=res)

    @router.get("/mcp")
    async def mcp_get() -> Response:
        # Stateless Streamable HTTP servers return 405 for standalone SSE stream GETs per MCP spec
        return Response(
            status_code=status.HTTP_405_METHOD_NOT_ALLOWED,
            headers={"Allow": "POST, DELETE"},
        )

    @router.delete("/mcp")
    async def mcp_delete() -> Response:
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    return router
