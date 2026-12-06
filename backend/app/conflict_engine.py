from __future__ import annotations

from datetime import date, datetime, time, timedelta, timezone
from typing import Iterable, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.models import (
    AlternativeSlot,
    CalendarEvent,
    ConflictDetailResponse,
    ConflictingEventInfo,
)

TIMEZONE_ALIASES: dict[str, str] = {
    "IST": "Asia/Kolkata",
    "UTC": "UTC",
    "GMT": "UTC",
    "EST": "America/New_York",
    "EDT": "America/New_York",
    "CST": "America/Chicago",
    "CDT": "America/Chicago",
    "MST": "America/Denver",
    "MDT": "America/Denver",
    "PST": "America/Los_Angeles",
    "PDT": "America/Los_Angeles",
    "BST": "Europe/London",
    "CET": "Europe/Berlin",
    "SGT": "Asia/Singapore",
    "JST": "Asia/Tokyo",
    "AEST": "Australia/Sydney",
}


def resolve_timezone(tz_name: Optional[str], default_tz: str = "Asia/Kolkata") -> tuple[str, ZoneInfo]:
    """Validate and resolve an IANA timezone name (or common abbreviation)."""
    raw = (tz_name or default_tz).strip()
    canonical = TIMEZONE_ALIASES.get(raw.upper(), raw)
    try:
        return canonical, ZoneInfo(canonical)
    except ZoneInfoNotFoundError as exc:
        raise ValueError(f"Unsupported timezone: '{raw}'. Use an IANA timezone like 'Asia/Kolkata' or 'UTC'.") from exc


def parse_iso_datetime(value: str, tz_name: str = "Asia/Kolkata") -> datetime:
    """Parse an ISO-8601 datetime or date string into a timezone-aware datetime."""
    if not value or not value.strip():
        raise ValueError("Datetime value cannot be empty.")

    cleaned = value.strip()
    _, tz = resolve_timezone(tz_name)

    if cleaned.endswith("Z"):
        cleaned = cleaned[:-1] + "+00:00"

    # Handle date-only strings like "2026-12-06"
    if len(cleaned) == 10 and cleaned[4] == "-" and cleaned[7] == "-":
        d = date.fromisoformat(cleaned)
        return datetime.combine(d, time(0, 0), tzinfo=tz)

    dt = datetime.fromisoformat(cleaned)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=tz)
    return dt


def intervals_overlap(
    start_a: datetime,
    end_a: datetime,
    start_b: datetime,
    end_b: datetime,
) -> bool:
    """Return True iff [start_a, end_a) and [start_b, end_b) strictly overlap.

    Exact back-to-back intervals like 14:00-15:00 and 15:00-16:00 do NOT overlap.
    """
    a_start = start_a.astimezone(timezone.utc)
    a_end = end_a.astimezone(timezone.utc)
    b_start = start_b.astimezone(timezone.utc)
    b_end = end_b.astimezone(timezone.utc)
    return a_start < b_end and b_start < a_end


def format_time_12h(dt: datetime) -> str:
    """Format a datetime as e.g. '2:30 PM' cross-platform (Windows & Linux)."""
    hour = dt.hour % 12
    if hour == 0:
        hour = 12
    meridiem = "AM" if dt.hour < 12 else "PM"
    return f"{hour}:{dt.minute:02d} {meridiem}"


def format_tz_abbrev(dt: datetime, tz_name: str) -> str:
    if tz_name == "Asia/Kolkata":
        return "IST"
    abbrev = dt.tzname() or tz_name
    if abbrev.startswith("+") or abbrev.startswith("-"):
        return f"UTC{abbrev}"
    return abbrev


def format_time_range(start_dt: datetime, end_dt: datetime, tz_name: str, include_date: bool = False) -> str:
    _, tz = resolve_timezone(tz_name)
    s_local = start_dt.astimezone(tz)
    e_local = end_dt.astimezone(tz)
    tz_label = format_tz_abbrev(s_local, tz_name)

    if include_date or s_local.date() != e_local.date():
        if s_local.date() == e_local.date():
            day_str = s_local.strftime("%b %d")
            return f"{day_str}, {format_time_12h(s_local)} – {format_time_12h(e_local)} {tz_label}"
        return (
            f"{s_local.strftime('%b %d')} {format_time_12h(s_local)} – "
            f"{e_local.strftime('%b %d')} {format_time_12h(e_local)} {tz_label}"
        )

    return f"{format_time_12h(s_local)} – {format_time_12h(e_local)} {tz_label}"


def _merge_intervals(intervals: list[tuple[datetime, datetime]]) -> list[tuple[datetime, datetime]]:
    if not intervals:
        return []
    sorted_iv = sorted(intervals, key=lambda pair: (pair[0], pair[1]))
    merged: list[tuple[datetime, datetime]] = [sorted_iv[0]]
    for start, end in sorted_iv[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    return merged


def _extract_busy_intervals(
    events: Iterable[CalendarEvent],
    default_tz: str,
    exclude_event_id: Optional[str] = None,
) -> list[tuple[datetime, datetime, CalendarEvent]]:
    busy: list[tuple[datetime, datetime, CalendarEvent]] = []
    for ev in events:
        if exclude_event_id and ev.id == exclude_event_id:
            continue
        if ev.transparency == "transparent":
            continue
        try:
            ev_tz = ev.timezone or default_tz
            ev_start = parse_iso_datetime(ev.start, ev_tz).astimezone(timezone.utc)
            ev_end = parse_iso_datetime(ev.end, ev_tz).astimezone(timezone.utc)
        except ValueError:
            continue
        if ev_end <= ev_start:
            continue
        busy.append((ev_start, ev_end, ev))
    return busy


def _generate_day_candidates(
    target_date: date,
    duration: timedelta,
    busy_utc: list[tuple[datetime, datetime]],
    tz: ZoneInfo,
    work_start_hour: int,
    work_end_hour: int,
) -> list[tuple[datetime, datetime]]:
    """Compute candidate free slots of `duration` within working hours on `target_date`."""
    work_start = datetime.combine(target_date, time(work_start_hour, 0), tzinfo=tz).astimezone(timezone.utc)
    work_end = datetime.combine(target_date, time(work_end_hour, 0), tzinfo=tz).astimezone(timezone.utc)

    if work_end - work_start < duration:
        return []

    clipped: list[tuple[datetime, datetime]] = []
    for b_start, b_end in busy_utc:
        if b_end <= work_start or b_start >= work_end:
            continue
        clipped.append((max(b_start, work_start), min(b_end, work_end)))

    merged_busy = _merge_intervals(clipped)

    gaps: list[tuple[datetime, datetime]] = []
    cursor = work_start
    for b_start, b_end in merged_busy:
        if b_start - cursor >= duration:
            gaps.append((cursor, b_start))
        cursor = max(cursor, b_end)
    if work_end - cursor >= duration:
        gaps.append((cursor, work_end))

    candidates: list[tuple[datetime, datetime]] = []
    seen: set[datetime] = set()

    def add_candidate(s: datetime) -> None:
        e = s + duration
        if s >= work_start and e <= work_end and s not in seen:
            seen.add(s)
            candidates.append((s, e))

    step = max(duration, timedelta(minutes=30))
    for gap_start, gap_end in gaps:
        # Start of gap (e.g., immediately after an existing meeting)
        add_candidate(gap_start)
        # End of gap minus duration (e.g., immediately before a conflicting meeting)
        add_candidate(gap_end - duration)
        # Additional non-overlapping slots across wide gaps
        pos = gap_start + step
        while pos + duration <= gap_end:
            add_candidate(pos)
            pos += step
        # Also try stepping by exact duration in case step > duration and gap fits multiple meetings
        if duration < step:
            pos = gap_start + duration
            while pos + duration <= gap_end:
                add_candidate(pos)
                pos += duration

    return candidates


def detect_conflicts_and_suggest_alternatives(
    requested_start: str,
    requested_end: str,
    events: Iterable[CalendarEvent],
    tz_name: str = "Asia/Kolkata",
    exclude_event_id: Optional[str] = None,
    work_start_hour: int = 9,
    work_end_hour: int = 18,
    min_alternatives: int = 2,
    max_alternatives: int = 4,
    now_utc: Optional[datetime] = None,
) -> ConflictDetailResponse:
    """Detect overlapping events and compute alternative available slots."""
    canonical_tz, tz = resolve_timezone(tz_name)
    req_start = parse_iso_datetime(requested_start, canonical_tz)
    req_end = parse_iso_datetime(requested_end, canonical_tz)

    req_start_utc = req_start.astimezone(timezone.utc)
    req_end_utc = req_end.astimezone(timezone.utc)

    if req_end_utc <= req_start_utc:
        raise ValueError("End time must be strictly after start time.")

    req_start_local = req_start_utc.astimezone(tz)
    req_end_local = req_end_utc.astimezone(tz)
    duration = req_end_utc - req_start_utc

    busy_with_events = _extract_busy_intervals(events, canonical_tz, exclude_event_id=exclude_event_id)

    conflicts: list[ConflictingEventInfo] = []
    for b_start, b_end, ev in busy_with_events:
        if intervals_overlap(req_start_utc, req_end_utc, b_start, b_end):
            conflicts.append(
                ConflictingEventInfo(
                    event_id=ev.id,
                    title=ev.title,
                    owner_name=ev.owner_name,
                    owner_email=ev.owner_email,
                    start=b_start.astimezone(tz).isoformat(),
                    end=b_end.astimezone(tz).isoformat(),
                    formatted_range=format_time_range(b_start, b_end, canonical_tz),
                )
            )

    conflicts.sort(key=lambda c: c.start)
    working_hours_label = f"{work_start_hour:02d}:00–{work_end_hour:02d}:00 {canonical_tz}"

    if not conflicts:
        return ConflictDetailResponse(
            conflict=False,
            message="Time slot is available.",
            conflicts=[],
            alternatives=[],
            working_hours=working_hours_label,
            requested_start=req_start_local.isoformat(),
            requested_end=req_end_local.isoformat(),
            timezone=canonical_tz,
        )

    busy_utc_only = [(b_start, b_end) for b_start, b_end, _ in busy_with_events]

    # Prefer non-past slots when the requested slot itself is in the future
    current_utc = now_utc.astimezone(timezone.utc) if now_utc else None
    prefer_future = current_utc is not None and req_start_utc >= (current_utc - timedelta(minutes=5))

    selected_slots: list[AlternativeSlot] = []
    selected_utc_intervals: list[tuple[datetime, datetime]] = []

    def pick_from_candidates(candidates: list[tuple[datetime, datetime]], is_same_day: bool) -> None:
        if not candidates:
            return

        filtered = candidates
        if prefer_future and current_utc is not None:
            # Never suggest already-elapsed slots on today's schedule when booking a current/future time
            filtered = [(s_utc, e_utc) for s_utc, e_utc in candidates if s_utc >= current_utc]
            if not filtered:
                return

        def sort_key(pair: tuple[datetime, datetime]) -> tuple[float, datetime]:
            s_utc, _ = pair
            distance = abs((s_utc - req_start_utc).total_seconds())
            return (distance, s_utc)

        ranked = sorted(filtered, key=sort_key)
        for s_utc, e_utc in ranked:
            if len(selected_slots) >= max_alternatives:
                break
            if any(intervals_overlap(s_utc, e_utc, ps, pe) for ps, pe in selected_utc_intervals):
                continue
            s_loc = s_utc.astimezone(tz)
            e_loc = e_utc.astimezone(tz)
            selected_utc_intervals.append((s_utc, e_utc))
            selected_slots.append(
                AlternativeSlot(
                    start=s_loc.isoformat(),
                    end=e_loc.isoformat(),
                    timezone=canonical_tz,
                    label=format_time_range(s_utc, e_utc, canonical_tz, include_date=not is_same_day),
                    same_day=is_same_day,
                )
            )

    # 1. Primary: Same day within normal working hours (e.g., 9:00 AM - 6:00 PM local time)
    same_day_candidates = _generate_day_candidates(
        target_date=req_start_local.date(),
        duration=duration,
        busy_utc=busy_utc_only,
        tz=tz,
        work_start_hour=work_start_hour,
        work_end_hour=work_end_hour,
    )
    pick_from_candidates(same_day_candidates, is_same_day=True)

    # 2. Fallback only if same-day working hours are too packed to yield min_alternatives
    if len(selected_slots) < min_alternatives:
        for day_offset in range(1, 4):
            if len(selected_slots) >= min_alternatives:
                break
            next_date = req_start_local.date() + timedelta(days=day_offset)
            next_day_candidates = _generate_day_candidates(
                target_date=next_date,
                duration=duration,
                busy_utc=busy_utc_only,
                tz=tz,
                work_start_hour=work_start_hour,
                work_end_hour=work_end_hour,
            )
            pick_from_candidates(next_day_candidates, is_same_day=False)

    # Sort displayed alternatives chronologically for clean presentation
    selected_slots.sort(key=lambda slot: slot.start)

    first = conflicts[0]
    if len(conflicts) == 1:
        msg = (
            f"Time slot overlaps with {first.owner_name}'s booking "
            f"\"{first.title}\" ({first.formatted_range})."
        )
    else:
        owners = ", ".join(dict.fromkeys(c.owner_name for c in conflicts))
        msg = (
            f"Time slot overlaps with {len(conflicts)} existing bookings "
            f"(by {owners}), starting with \"{first.title}\" ({first.formatted_range})."
        )

    return ConflictDetailResponse(
        conflict=True,
        message=msg,
        conflicts=conflicts,
        alternatives=selected_slots,
        working_hours=working_hours_label,
        requested_start=req_start_local.isoformat(),
        requested_end=req_end_local.isoformat(),
        timezone=canonical_tz,
    )
