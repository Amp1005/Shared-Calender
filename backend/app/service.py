from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

from app.config import Settings
from app.conflict_engine import (
    detect_conflicts_and_suggest_alternatives,
    intervals_overlap,
    parse_iso_datetime,
    resolve_timezone,
)
from app.database import CalendarDatabase
from app.google_calendar import CalendarGateway
from app.models import (
    CalendarEvent,
    ConflictCheckRequest,
    ConflictDetailResponse,
    ConflictLogEntry,
    DeleteEventResponse,
    EventCreateRequest,
    EventListResponse,
    EventUpdateRequest,
    OverlapMessage,
    OverlapMessageCreate,
    UserIdentity,
)


class EventConflictError(Exception):
    """Raised when creating or updating an event overlaps an existing booking."""

    def __init__(self, detail: ConflictDetailResponse) -> None:
        super().__init__(detail.message)
        self.detail = detail


class EventNotFoundError(Exception):
    """Raised when an event ID does not exist on the shared calendar."""


class EventPermissionError(Exception):
    """Raised when a user tries to modify or delete an event owned by someone else."""


def _annotate_overlapping_events(
    events: list[CalendarEvent],
    default_tz: str,
) -> list[CalendarEvent]:
    """Flag any events that currently overlap another opaque event on the shared calendar."""
    parsed_intervals: list[tuple[int, datetime, datetime, CalendarEvent]] = []
    for idx, ev in enumerate(events):
        if ev.transparency == "transparent":
            continue
        try:
            s = parse_iso_datetime(ev.start, ev.timezone or default_tz).astimezone(timezone.utc)
            e = parse_iso_datetime(ev.end, ev.timezone or default_tz).astimezone(timezone.utc)
            if e > s:
                parsed_intervals.append((idx, s, e, ev))
        except ValueError:
            continue

    conflict_map: dict[int, list[str]] = {i: [] for i in range(len(events))}
    conflict_ids_map: dict[int, list[str]] = {i: [] for i in range(len(events))}
    for i in range(len(parsed_intervals)):
        idx_a, sa, ea, ev_a = parsed_intervals[i]
        for j in range(i + 1, len(parsed_intervals)):
            idx_b, sb, eb, ev_b = parsed_intervals[j]
            if intervals_overlap(sa, ea, sb, eb):
                conflict_map[idx_a].append(f"{ev_b.title} ({ev_b.owner_name})")
                conflict_map[idx_b].append(f"{ev_a.title} ({ev_a.owner_name})")
                conflict_ids_map[idx_a].append(ev_b.id)
                conflict_ids_map[idx_b].append(ev_a.id)

    annotated: list[CalendarEvent] = []
    for idx, ev in enumerate(events):
        others = conflict_map.get(idx) or []
        other_ids = conflict_ids_map.get(idx) or []
        annotated.append(
            ev.model_copy(
                update={
                    "has_conflict": len(others) > 0,
                    "conflict_with": others,
                    "conflict_event_ids": other_ids,
                }
            )
        )
    return annotated


class CalendarService:
    """Core orchestration layer shared by REST endpoints and the Streamable HTTP MCP server."""

    def __init__(
        self,
        settings: Settings,
        db: CalendarDatabase,
        gateway: CalendarGateway,
    ) -> None:
        self.settings = settings
        self.db = db
        self.gateway = gateway

    def _default_window(self, tz_name: str) -> tuple[datetime, datetime]:
        _, tz = resolve_timezone(tz_name, self.settings.default_timezone)
        now_local = datetime.now(tz)
        start = (now_local - timedelta(days=7)).replace(hour=0, minute=0, second=0, microsecond=0)
        end = (now_local + timedelta(days=30)).replace(hour=23, minute=59, second=59, microsecond=0)
        return start.astimezone(timezone.utc), end.astimezone(timezone.utc)

    def _fetch_day_window_events(
        self,
        user: UserIdentity,
        target_start_utc: datetime,
        target_end_utc: datetime,
        tz_name: str,
    ) -> list[CalendarEvent]:
        """Fetch a generous multi-day window around the target event for accurate conflict & fallback checks."""
        window_start = (target_start_utc - timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        window_end = (target_end_utc + timedelta(days=4)).replace(hour=23, minute=59, second=59, microsecond=0)
        live_events = self.gateway.list_events(
            user=user,
            time_min_utc=window_start,
            time_max_utc=window_end,
            target_timezone=tz_name,
            existing_metadata={},
        )
        # Re-hydrate metadata from MongoDB for accurate owner names on events created before extendedProps
        meta_map = self.db.get_events_metadata_map([e.id for e in live_events])
        enriched: list[CalendarEvent] = []
        for ev in live_events:
            meta = meta_map.get(ev.id)
            if meta and ev.source == "google_calendar":
                resolved_email = meta.get("owner_email", ev.owner_email)
                resolved_name = self.settings.resolve_display_name(
                    resolved_email, meta.get("owner_name", ev.owner_name)
                )
                ev = ev.model_copy(
                    update={
                        "owner_email": resolved_email,
                        "owner_name": resolved_name,
                        "source": meta.get("source", ev.source),
                    }
                )
            else:
                ev = ev.model_copy(
                    update={
                        "owner_name": self.settings.resolve_display_name(
                            ev.owner_email, ev.owner_name
                        )
                    }
                )
            enriched.append(ev)
        return enriched

    def list_events(
        self,
        user: UserIdentity,
        time_min: Optional[str] = None,
        time_max: Optional[str] = None,
        tz_name: Optional[str] = None,
    ) -> EventListResponse:
        canonical_tz, _ = resolve_timezone(tz_name, self.settings.default_timezone)
        if time_min and time_max:
            t_min = parse_iso_datetime(time_min, canonical_tz).astimezone(timezone.utc)
            t_max = parse_iso_datetime(time_max, canonical_tz).astimezone(timezone.utc)
            if t_max <= t_min:
                raise ValueError("time_max must be after time_min.")
        else:
            t_min, t_max = self._default_window(canonical_tz)

        # Pass empty map first, then enrich from MongoDB using the fetched IDs
        raw_events = self.gateway.list_events(
            user=user,
            time_min_utc=t_min,
            time_max_utc=t_max,
            target_timezone=canonical_tz,
            existing_metadata={},
        )
        meta_map = self.db.get_events_metadata_map([e.id for e in raw_events])
        enriched: list[CalendarEvent] = []
        for ev in raw_events:
            meta = meta_map.get(ev.id)
            if meta and ev.source == "google_calendar" and meta.get("source") in ("web", "mcp"):
                resolved_email = meta.get("owner_email", ev.owner_email)
                resolved_name = self.settings.resolve_display_name(
                    resolved_email, meta.get("owner_name", ev.owner_name)
                )
                ev = ev.model_copy(
                    update={
                        "owner_email": resolved_email,
                        "owner_name": resolved_name,
                        "source": meta.get("source", ev.source),
                    }
                )
            else:
                ev = ev.model_copy(
                    update={
                        "owner_name": self.settings.resolve_display_name(
                            ev.owner_email, ev.owner_name
                        )
                    }
                )
            enriched.append(ev)

        self.db.sync_events_window(
            enriched,
            window_start_iso=t_min.isoformat(),
            window_end_iso=t_max.isoformat(),
        )

        annotated = _annotate_overlapping_events(enriched, canonical_tz)

        return EventListResponse(
            events=annotated,
            calendar_id=self.settings.google_calendar_id or "shared-calendar",
            timezone=canonical_tz,
            synced_at=datetime.now(timezone.utc).isoformat(),
            count=len(annotated),
            conflict_count=self.db.count_conflict_logs(),
            current_user_name=self.settings.resolve_display_name(user.email, user.name),
        )

    def list_public_preview_events(
        self,
        time_min: Optional[str] = None,
        time_max: Optional[str] = None,
        tz_name: Optional[str] = None,
    ) -> EventListResponse:
        """Read-only calendar preview for reviewers without requiring Gmail login."""
        fallback_doc = self.db.get_any_refresh_token()
        preview_email = (fallback_doc or {}).get("email") or "reviewer@sharedcal.local"
        preview_user = UserIdentity(
            email=preview_email,
            name="Reviewer Preview",
            auth_source="mcp_api_key",
        )
        res = self.list_events(
            user=preview_user,
            time_min=time_min,
            time_max=time_max,
            tz_name=tz_name,
        )
        # Mask personal email addresses in public read-only preview while keeping User A / User B labels
        sanitized: list[CalendarEvent] = []
        for ev in res.events:
            slug = ev.owner_name.lower().replace(" ", "-") or "member"
            sanitized.append(
                ev.model_copy(
                    update={
                        "owner_email": f"{slug}@shared-calendar",
                        "html_link": None,
                    }
                )
            )
        return res.model_copy(
            update={
                "events": sanitized,
                "calendar_id": "shared-calendar-preview",
                "current_user_name": "Reviewer (Read-Only)",
            }
        )

    def get_event(
        self,
        user: UserIdentity,
        event_id: str,
        tz_name: Optional[str] = None,
    ) -> CalendarEvent:
        canonical_tz, _ = resolve_timezone(tz_name, self.settings.default_timezone)
        stored_meta = self.db.get_event_metadata(event_id)
        ev = self.gateway.get_event(
            user=user,
            event_id=event_id,
            target_timezone=canonical_tz,
            existing_metadata=stored_meta,
        )
        if ev is None:
            raise EventNotFoundError(f"Event '{event_id}' not found on the shared calendar.")
        return ev

    def check_conflicts(
        self,
        user: UserIdentity,
        req: ConflictCheckRequest,
    ) -> ConflictDetailResponse:
        canonical_tz, _ = resolve_timezone(req.timezone, self.settings.default_timezone)
        start_dt = parse_iso_datetime(req.start, canonical_tz)
        end_dt = parse_iso_datetime(req.end, canonical_tz)
        if end_dt <= start_dt:
            raise ValueError("End time must be strictly after start time.")

        existing_events = self._fetch_day_window_events(
            user=user,
            target_start_utc=start_dt.astimezone(timezone.utc),
            target_end_utc=end_dt.astimezone(timezone.utc),
            tz_name=canonical_tz,
        )

        return detect_conflicts_and_suggest_alternatives(
            requested_start=start_dt.isoformat(),
            requested_end=end_dt.isoformat(),
            events=existing_events,
            tz_name=canonical_tz,
            exclude_event_id=req.exclude_event_id,
            work_start_hour=self.settings.working_hours_start,
            work_end_hour=self.settings.working_hours_end,
            now_utc=datetime.now(timezone.utc),
        )

    def create_event(
        self,
        user: UserIdentity,
        req: EventCreateRequest,
    ) -> CalendarEvent:
        canonical_tz, _ = resolve_timezone(req.timezone, self.settings.default_timezone)
        start_dt = parse_iso_datetime(req.start, canonical_tz)
        end_dt = parse_iso_datetime(req.end, canonical_tz)
        if end_dt <= start_dt:
            raise ValueError("End time must be strictly after start time.")

        source = "mcp" if user.auth_source == "mcp_api_key" else "web"

        existing_events = self._fetch_day_window_events(
            user=user,
            target_start_utc=start_dt.astimezone(timezone.utc),
            target_end_utc=end_dt.astimezone(timezone.utc),
            tz_name=canonical_tz,
        )

        conflict_result = detect_conflicts_and_suggest_alternatives(
            requested_start=start_dt.isoformat(),
            requested_end=end_dt.isoformat(),
            events=existing_events,
            tz_name=canonical_tz,
            work_start_hour=self.settings.working_hours_start,
            work_end_hour=self.settings.working_hours_end,
            now_utc=datetime.now(timezone.utc),
        )

        if conflict_result.conflict:
            self.db.log_conflict(
                attempted_by_email=user.email,
                attempted_by_name=user.name,
                attempted_title=req.title,
                action="create",
                source=source,
                detail=conflict_result,
            )
            if not req.allow_conflict:
                raise EventConflictError(conflict_result)

        created = self.gateway.create_event(
            user=user,
            title=req.title,
            start_dt=start_dt,
            end_dt=end_dt,
            tz_name=canonical_tz,
            description=req.description,
            source=source,
        )
        if conflict_result.conflict:
            created = created.model_copy(
                update={
                    "has_conflict": True,
                    "conflict_with": [
                        f"{c.title} ({c.owner_name})" for c in conflict_result.conflicts
                    ],
                }
            )
        self.db.upsert_event(created)
        return created

    def _assert_event_owner(self, user: UserIdentity, existing: CalendarEvent, action: str) -> None:
        owner_email = (existing.owner_email or "").strip().lower()
        caller_email = (user.email or "").strip().lower()
        if owner_email and owner_email != "unknown@calendar.google.com" and owner_email != caller_email:
            raise EventPermissionError(
                f"Only {existing.owner_name} ({existing.owner_email}) can {action} this event."
            )

    def update_event(
        self,
        user: UserIdentity,
        event_id: str,
        req: EventUpdateRequest,
    ) -> CalendarEvent:
        stored_meta = self.db.get_event_metadata(event_id)
        target_tz = req.timezone or (stored_meta or {}).get("timezone") or self.settings.default_timezone
        canonical_tz, _ = resolve_timezone(target_tz, self.settings.default_timezone)

        existing: Optional[CalendarEvent] = None
        existing_events: Optional[list[CalendarEvent]] = None

        # Optimization: when both new start & end are given, fetch the day window once and reuse
        # the target event from that list if present (saves a full Google Calendar API round-trip!)
        if req.start and req.end:
            tentative_start = parse_iso_datetime(req.start, canonical_tz)
            tentative_end = parse_iso_datetime(req.end, canonical_tz)
            if tentative_end <= tentative_start:
                raise ValueError("End time must be strictly after start time.")
            existing_events = self._fetch_day_window_events(
                user=user,
                target_start_utc=tentative_start.astimezone(timezone.utc),
                target_end_utc=tentative_end.astimezone(timezone.utc),
                tz_name=canonical_tz,
            )
            for candidate in existing_events:
                if candidate.id == event_id:
                    existing = candidate
                    break

        if existing is None:
            existing = self.gateway.get_event(
                user=user,
                event_id=event_id,
                target_timezone=canonical_tz,
                existing_metadata=stored_meta,
            )
        if existing is None:
            raise EventNotFoundError(f"Event '{event_id}' not found on the shared calendar.")

        self._assert_event_owner(user, existing, "edit")

        new_title = req.title if req.title is not None else existing.title
        new_description = req.description if req.description is not None else existing.description
        new_start = parse_iso_datetime(req.start or existing.start, canonical_tz)
        new_end = parse_iso_datetime(req.end or existing.end, canonical_tz)
        if new_end <= new_start:
            raise ValueError("End time must be strictly after start time.")

        source = "mcp" if user.auth_source == "mcp_api_key" else "web"

        if existing_events is None:
            existing_events = self._fetch_day_window_events(
                user=user,
                target_start_utc=new_start.astimezone(timezone.utc),
                target_end_utc=new_end.astimezone(timezone.utc),
                tz_name=canonical_tz,
            )

        conflict_result = detect_conflicts_and_suggest_alternatives(
            requested_start=new_start.isoformat(),
            requested_end=new_end.isoformat(),
            events=existing_events,
            tz_name=canonical_tz,
            exclude_event_id=event_id,
            work_start_hour=self.settings.working_hours_start,
            work_end_hour=self.settings.working_hours_end,
            now_utc=datetime.now(timezone.utc),
        )

        if conflict_result.conflict:
            self.db.log_conflict(
                attempted_by_email=user.email,
                attempted_by_name=user.name,
                attempted_title=new_title,
                action="update",
                source=source,
                detail=conflict_result,
            )
            if not req.allow_conflict:
                raise EventConflictError(conflict_result)

        updated = self.gateway.update_event(
            user=user,
            event_id=event_id,
            title=new_title,
            start_dt=new_start,
            end_dt=new_end,
            tz_name=canonical_tz,
            description=new_description,
            source=source,
            existing_owner_email=existing.owner_email,
            existing_owner_name=existing.owner_name,
        )
        if conflict_result.conflict:
            updated = updated.model_copy(
                update={
                    "has_conflict": True,
                    "conflict_with": [
                        f"{c.title} ({c.owner_name})" for c in conflict_result.conflicts
                    ],
                }
            )
        self.db.upsert_event(updated)
        return updated

    def delete_event(self, user: UserIdentity, event_id: str) -> DeleteEventResponse:
        stored_meta = self.db.get_event_metadata(event_id)
        existing = self.gateway.get_event(
            user=user,
            event_id=event_id,
            target_timezone=self.settings.default_timezone,
            existing_metadata=stored_meta,
        )
        if existing is None:
            raise EventNotFoundError(f"Event '{event_id}' not found on the shared calendar.")

        self._assert_event_owner(user, existing, "delete")

        self.gateway.delete_event(user=user, event_id=event_id)
        self.db.delete_event(event_id)
        return DeleteEventResponse(
            deleted=True,
            event_id=event_id,
            title=existing.title,
            message=f"Deleted event \"{existing.title}\" from the shared calendar.",
        )

    def list_conflict_logs(self, limit: int = 25) -> list[ConflictLogEntry]:
        return self.db.list_conflict_logs(limit=limit)

    def list_overlap_messages(
        self,
        event_id: str,
        related_event_ids: Optional[list[str]] = None,
    ) -> list[OverlapMessage]:
        ids = [event_id, *(related_event_ids or [])]
        return self.db.list_overlap_messages(ids)

    def post_overlap_message(
        self,
        user: UserIdentity,
        event_id: str,
        req: OverlapMessageCreate,
    ) -> OverlapMessage:
        ids = [event_id, *req.related_event_ids]
        return self.db.create_overlap_message(
            event_ids=ids,
            author_email=user.email,
            author_name=user.name,
            text=req.text,
        )

    def delete_overlap_message(
        self,
        user: UserIdentity,
        message_id: str,
    ) -> None:
        existing = self.db.get_overlap_message(message_id)
        if existing is None:
            raise EventNotFoundError(f"Message '{message_id}' not found.")
        if existing.author_email.lower() != user.email.strip().lower():
            raise EventPermissionError(
                f"Only {existing.author_name} can delete this note."
            )
        self.db.delete_overlap_message(message_id)
