from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app.conflict_engine import (
    detect_conflicts_and_suggest_alternatives,
    intervals_overlap,
    parse_iso_datetime,
)
from app.models import CalendarEvent


def _make_event(
    event_id: str,
    title: str,
    start: str,
    end: str,
    owner_name: str = "User A",
    owner_email: str = "usera@gmail.com",
    tz: str = "Asia/Kolkata",
    transparency: str = "opaque",
) -> CalendarEvent:
    return CalendarEvent(
        id=event_id,
        title=title,
        start=start,
        end=end,
        timezone=tz,
        owner_name=owner_name,
        owner_email=owner_email,
        source="web",
        transparency=transparency,
    )


def test_back_to_back_boundaries_are_non_conflicting():
    # 14:00-15:00 and 15:00-16:00 must NOT conflict
    s1 = parse_iso_datetime("2026-12-10T14:00:00+05:30", "Asia/Kolkata")
    e1 = parse_iso_datetime("2026-12-10T15:00:00+05:30", "Asia/Kolkata")
    s2 = parse_iso_datetime("2026-12-10T15:00:00+05:30", "Asia/Kolkata")
    e2 = parse_iso_datetime("2026-12-10T16:00:00+05:30", "Asia/Kolkata")
    assert intervals_overlap(s1, e1, s2, e2) is False

    existing = [_make_event("e1", "Design Sync", "2026-12-10T14:00:00+05:30", "2026-12-10T15:00:00+05:30")]
    result = detect_conflicts_and_suggest_alternatives(
        requested_start="2026-12-10T15:00:00+05:30",
        requested_end="2026-12-10T16:00:00+05:30",
        events=existing,
        tz_name="Asia/Kolkata",
    )
    assert result.conflict is False
    assert result.conflicts == []


def test_cross_timezone_overlap_and_alternative_slots():
    # User A booked 09:00-10:00 UTC == 14:30-15:30 IST
    existing = [
        _make_event(
            "e1",
            "Architecture Review",
            "2026-12-10T09:00:00Z",
            "2026-12-10T10:00:00Z",
            owner_name="Alice (User A)",
            owner_email="alice@gmail.com",
            tz="UTC",
        )
    ]

    # User B tries to book 2:00 PM - 3:00 PM IST
    result = detect_conflicts_and_suggest_alternatives(
        requested_start="2026-12-10T14:00:00+05:30",
        requested_end="2026-12-10T15:00:00+05:30",
        events=existing,
        tz_name="Asia/Kolkata",
        work_start_hour=9,
        work_end_hour=18,
    )

    assert result.conflict is True
    assert len(result.conflicts) == 1
    assert result.conflicts[0].owner_name == "Alice (User A)"
    assert result.conflicts[0].owner_email == "alice@gmail.com"
    assert "2:30 PM" in result.conflicts[0].formatted_range
    assert "3:30 PM" in result.conflicts[0].formatted_range

    # Must suggest at least 2 same-day slots within 9 AM - 6 PM IST that do NOT overlap User A
    assert len(result.alternatives) >= 2
    assert all(slot.same_day for slot in result.alternatives)
    existing_start = parse_iso_datetime("2026-12-10T14:30:00+05:30", "Asia/Kolkata")
    existing_end = parse_iso_datetime("2026-12-10T15:30:00+05:30", "Asia/Kolkata")
    for slot in result.alternatives:
        s = parse_iso_datetime(slot.start, "Asia/Kolkata")
        e = parse_iso_datetime(slot.end, "Asia/Kolkata")
        assert 9 <= s.hour < 18
        assert e.hour < 18 or (e.hour == 18 and e.minute == 0)
        assert not intervals_overlap(s, e, existing_start, existing_end)


def test_exclude_self_when_rescheduling():
    existing = [
        _make_event("e1", "Sprint Planning", "2026-12-10T11:00:00+05:30", "2026-12-10T12:00:00+05:30")
    ]
    # Moving e1 from 11:00-12:00 to 11:30-12:30 should NOT conflict with itself
    result = detect_conflicts_and_suggest_alternatives(
        requested_start="2026-12-10T11:30:00+05:30",
        requested_end="2026-12-10T12:30:00+05:30",
        events=existing,
        tz_name="Asia/Kolkata",
        exclude_event_id="e1",
    )
    assert result.conflict is False


def test_transparent_all_day_event_does_not_block():
    existing = [
        _make_event(
            "holiday-1",
            "Company Holiday",
            "2026-12-10T00:00:00+05:30",
            "2026-12-11T00:00:00+05:30",
            transparency="transparent",
        )
    ]
    result = detect_conflicts_and_suggest_alternatives(
        requested_start="2026-12-10T10:00:00+05:30",
        requested_end="2026-12-10T11:00:00+05:30",
        events=existing,
        tz_name="Asia/Kolkata",
    )
    assert result.conflict is False


def test_fully_booked_day_falls_back_to_next_day():
    existing = [
        _make_event("all-day-block", "Full Day Offsite", "2026-12-10T09:00:00+05:30", "2026-12-10T18:00:00+05:30")
    ]
    result = detect_conflicts_and_suggest_alternatives(
        requested_start="2026-12-10T11:00:00+05:30",
        requested_end="2026-12-10T12:00:00+05:30",
        events=existing,
        tz_name="Asia/Kolkata",
        now_utc=datetime(2026, 12, 10, 3, 0, tzinfo=timezone.utc),
    )
    assert result.conflict is True
    assert len(result.alternatives) >= 2
    assert all(slot.same_day is False for slot in result.alternatives)


def test_invalid_time_range_raises_value_error():
    with pytest.raises(ValueError):
        detect_conflicts_and_suggest_alternatives(
            requested_start="2026-12-10T15:00:00+05:30",
            requested_end="2026-12-10T14:00:00+05:30",
            events=[],
            tz_name="Asia/Kolkata",
        )


def test_does_not_suggest_already_elapsed_slots_today():
    # Current time is 3:30 PM IST (10:00 UTC) on 2026-12-10; 4:00-6:00 PM is booked
    now_utc = datetime(2026, 12, 10, 10, 0, tzinfo=timezone.utc)
    existing = [
        _make_event("e1", "Late Workshop", "2026-12-10T16:00:00+05:30", "2026-12-10T18:00:00+05:30")
    ]
    result = detect_conflicts_and_suggest_alternatives(
        requested_start="2026-12-10T16:30:00+05:30",
        requested_end="2026-12-10T17:30:00+05:30",
        events=existing,
        tz_name="Asia/Kolkata",
        now_utc=now_utc,
    )
    assert result.conflict is True
    assert len(result.alternatives) >= 2
    for slot in result.alternatives:
        s_utc = parse_iso_datetime(slot.start, "Asia/Kolkata").astimezone(timezone.utc)
        assert s_utc >= now_utc
