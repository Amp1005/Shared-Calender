from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Optional
from uuid import uuid4

import mongomock
import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.conflict_engine import parse_iso_datetime, resolve_timezone
from app.database import CalendarDatabase
from app.main import create_app
from app.models import CalendarEvent, UserIdentity
from app.service import CalendarService


class FakeGoogleCalendarGateway:
    """In-memory mock of Google Calendar API v3 for deterministic end-to-end API & MCP tests."""

    def __init__(self) -> None:
        self.store: dict[str, CalendarEvent] = {}

    def list_events(
        self,
        user: UserIdentity,
        time_min_utc: datetime,
        time_max_utc: datetime,
        target_timezone: str,
        existing_metadata: dict[str, dict[str, Any]],
    ) -> list[CalendarEvent]:
        canonical_tz, tz = resolve_timezone(target_timezone)
        results: list[CalendarEvent] = []
        for ev in self.store.values():
            s = parse_iso_datetime(ev.start, ev.timezone).astimezone(timezone.utc)
            e = parse_iso_datetime(ev.end, ev.timezone).astimezone(timezone.utc)
            if e > time_min_utc and s < time_max_utc:
                results.append(
                    ev.model_copy(
                        update={
                            "start": s.astimezone(tz).isoformat(),
                            "end": e.astimezone(tz).isoformat(),
                            "timezone": canonical_tz,
                        }
                    )
                )
        results.sort(key=lambda x: x.start)
        return results

    def get_event(
        self,
        user: UserIdentity,
        event_id: str,
        target_timezone: str,
        existing_metadata: Optional[dict[str, Any]] = None,
    ) -> Optional[CalendarEvent]:
        ev = self.store.get(event_id)
        if not ev:
            return None
        canonical_tz, tz = resolve_timezone(target_timezone)
        s = parse_iso_datetime(ev.start, ev.timezone).astimezone(tz)
        e = parse_iso_datetime(ev.end, ev.timezone).astimezone(tz)
        return ev.model_copy(
            update={"start": s.isoformat(), "end": e.isoformat(), "timezone": canonical_tz}
        )

    def create_event(
        self,
        user: UserIdentity,
        title: str,
        start_dt: datetime,
        end_dt: datetime,
        tz_name: str,
        description: str,
        source: str,
    ) -> CalendarEvent:
        canonical_tz, tz = resolve_timezone(tz_name)
        ev_id = f"gcal_{uuid4().hex[:10]}"
        now = datetime.now(timezone.utc).isoformat()
        ev = CalendarEvent(
            id=ev_id,
            title=title,
            description=description,
            start=start_dt.astimezone(tz).isoformat(),
            end=end_dt.astimezone(tz).isoformat(),
            timezone=canonical_tz,
            owner_email=user.email.lower(),
            owner_name=user.name,
            source=source,  # type: ignore[arg-type]
            html_link=f"https://calendar.google.com/event?eid={ev_id}",
            created_at=now,
            updated_at=now,
        )
        self.store[ev_id] = ev
        return ev

    def update_event(
        self,
        user: UserIdentity,
        event_id: str,
        title: str,
        start_dt: datetime,
        end_dt: datetime,
        tz_name: str,
        description: str,
        source: str,
        existing_owner_email: Optional[str] = None,
        existing_owner_name: Optional[str] = None,
    ) -> CalendarEvent:
        canonical_tz, tz = resolve_timezone(tz_name)
        existing = self.store[event_id]
        updated = existing.model_copy(
            update={
                "title": title,
                "description": description,
                "start": start_dt.astimezone(tz).isoformat(),
                "end": end_dt.astimezone(tz).isoformat(),
                "timezone": canonical_tz,
                "owner_email": (existing_owner_email or existing.owner_email).lower(),
                "owner_name": existing_owner_name or existing.owner_name,
                "source": source,
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        self.store[event_id] = updated
        return updated

    def delete_event(self, user: UserIdentity, event_id: str) -> None:
        self.store.pop(event_id, None)


@pytest.fixture()
def test_env(monkeypatch: pytest.MonkeyPatch):
    api_keys = {
        "key-user-a": {"email": "alice@gmail.com", "name": "Alice (User A)"},
        "key-user-b": {"email": "bob@gmail.com", "name": "Bob (User B)"},
    }
    settings = Settings(
        mongodb_uri="mongodb://mock",
        google_calendar_id="shared-cal-test@group.calendar.google.com",
        backend_internal_secret="internal-secret-test",
        mcp_api_keys_json=json.dumps(api_keys),
        default_timezone="Asia/Kolkata",
        working_hours_start=9,
        working_hours_end=18,
    )
    get_settings.cache_clear()
    monkeypatch.setattr("app.config.get_settings", lambda: settings)
    monkeypatch.setattr("app.auth.get_settings", lambda: settings)
    monkeypatch.setattr("app.main.get_settings", lambda: settings)
    monkeypatch.setattr("app.mcp_http.get_settings", lambda: settings)

    mock_client = mongomock.MongoClient()
    db = CalendarDatabase(
        mock_client["shared_calendar_test"],
        encryption_secret=settings.backend_internal_secret,
    )
    gateway = FakeGoogleCalendarGateway()
    service = CalendarService(settings, db, gateway)

    app = create_app(service_provider=lambda: service)
    client = TestClient(app)
    yield client, service, gateway
    get_settings.cache_clear()


def test_multi_user_crud_conflict_and_resolution_flow(test_env):
    client, _service, _gateway = test_env
    headers_a = {"Authorization": "Bearer key-user-a"}
    headers_b = {"Authorization": "Bearer key-user-b"}

    # 1. User A books 2:30 PM - 3:30 PM IST
    r1 = client.post(
        "/events",
        headers=headers_a,
        json={
            "title": "Architecture Review",
            "start": "2026-12-12T14:30:00+05:30",
            "end": "2026-12-12T15:30:00+05:30",
            "timezone": "Asia/Kolkata",
            "description": "Q4 architecture",
        },
    )
    assert r1.status_code == 201
    ev_a = r1.json()
    assert ev_a["owner_name"] == "Alice (User A)"

    # 2. User B tries overlapping 2:00 PM - 3:00 PM IST -> 409 Conflict + alternatives
    r2 = client.post(
        "/events",
        headers=headers_b,
        json={
            "title": "Design Sync",
            "start": "2026-12-12T14:00:00+05:30",
            "end": "2026-12-12T15:00:00+05:30",
            "timezone": "Asia/Kolkata",
        },
    )
    assert r2.status_code == 409
    conflict_body = r2.json()
    assert conflict_body["conflict"] is True
    assert conflict_body["conflicts"][0]["owner_name"] == "Alice (User A)"
    assert len(conflict_body["alternatives"]) >= 2

    # 3. Conflict must be recorded in MongoDB conflict logs
    logs_resp = client.get("/conflicts", headers=headers_b)
    assert logs_resp.status_code == 200
    logs = logs_resp.json()
    assert len(logs) == 1
    assert logs[0]["attempted_by_email"] == "bob@gmail.com"
    assert logs[0]["attempted_title"] == "Design Sync"

    # 4. User B books the first suggested alternative slot -> 201 Created
    chosen = conflict_body["alternatives"][0]
    r3 = client.post(
        "/events",
        headers=headers_b,
        json={
            "title": "Design Sync",
            "start": chosen["start"],
            "end": chosen["end"],
            "timezone": "Asia/Kolkata",
        },
    )
    assert r3.status_code == 201
    ev_b = r3.json()
    assert ev_b["owner_name"] == "Bob (User B)"

    # 5. User B tries to move Design Sync to overlap User A -> 409 Conflict
    r4 = client.patch(
        f"/events/{ev_b['id']}",
        headers=headers_b,
        json={
            "start": "2026-12-12T15:00:00+05:30",
            "end": "2026-12-12T16:00:00+05:30",
            "timezone": "Asia/Kolkata",
        },
    )
    assert r4.status_code == 409

    # 6. User B moves Design Sync to exact back-to-back 3:30 PM - 4:30 PM IST -> 200 OK
    r5 = client.patch(
        f"/events/{ev_b['id']}",
        headers=headers_b,
        json={
            "start": "2026-12-12T15:30:00+05:30",
            "end": "2026-12-12T16:30:00+05:30",
            "timezone": "Asia/Kolkata",
        },
    )
    assert r5.status_code == 200
    assert "15:30:00" in r5.json()["start"]

    # 7. Delete User B's event -> 200 OK and removed from listing
    r6 = client.delete(f"/events/{ev_b['id']}", headers=headers_b)
    assert r6.status_code == 200
    assert r6.json()["deleted"] is True

    listing = client.get(
        "/events",
        headers=headers_a,
        params={
            "time_min": "2026-12-12T00:00:00+05:30",
            "time_max": "2026-12-12T23:59:59+05:30",
            "timezone": "Asia/Kolkata",
        },
    )
    assert listing.status_code == 200
    assert listing.json()["count"] == 1
    assert listing.json()["conflict_count"] == 2
    assert listing.json()["events"][0]["id"] == ev_a["id"]

    # 8. GET /events/{id} returns single event cleanly
    single = client.get(f"/events/{ev_a['id']}", headers=headers_a)
    assert single.status_code == 200
    assert single.json()["title"] == "Architecture Review"


def test_oauth_token_encrypted_at_rest_in_mongodb(test_env):
    client, service, _gateway = test_env
    resp = client.post(
        "/auth/sync-token",
        headers={"X-Internal-Secret": "internal-secret-test"},
        json={
            "email": "alice@gmail.com",
            "name": "Alice",
            "access_token": "ya29.secret-access-token",
            "refresh_token": "1//0g-secret-refresh-token",
        },
    )
    assert resp.status_code == 204

    raw_doc = service.db.user_tokens.find_one({"email": "alice@gmail.com"})
    assert raw_doc is not None
    assert str(raw_doc["refresh_token"]).startswith("enc:")
    assert "1//0g-secret-refresh-token" not in str(raw_doc["refresh_token"])

    decrypted = service.db.get_user_token("alice@gmail.com")
    assert decrypted is not None
    assert decrypted["refresh_token"] == "1//0g-secret-refresh-token"
    assert decrypted["access_token"] == "ya29.secret-access-token"


def test_ownership_protection_and_flagged_overlapping_events(test_env):
    client, _service, _gateway = test_env
    headers_a = {"Authorization": "Bearer key-user-a"}
    headers_b = {"Authorization": "Bearer key-user-b"}

    # User A books 2:30 PM - 3:30 PM with an agenda
    r_a = client.post(
        "/events",
        headers=headers_a,
        json={
            "title": "Board Strategy",
            "start": "2026-12-15T14:30:00+05:30",
            "end": "2026-12-15T15:30:00+05:30",
            "timezone": "Asia/Kolkata",
            "description": "Review Q1 roadmap and budget",
        },
    )
    assert r_a.status_code == 201
    ev_a = r_a.json()

    # User B CANNOT edit or delete User A's meeting (403 Forbidden)
    r_edit_forbidden = client.patch(
        f"/events/{ev_a['id']}",
        headers=headers_b,
        json={"title": "Hijacked Title"},
    )
    assert r_edit_forbidden.status_code == 403

    r_del_forbidden = client.delete(f"/events/{ev_a['id']}", headers=headers_b)
    assert r_del_forbidden.status_code == 403

    # User B CANNOT delete User A's meeting via MCP either
    mcp_del_forbidden = client.post(
        "/mcp",
        headers=headers_b,
        json={
            "jsonrpc": "2.0",
            "id": 10,
            "method": "tools/call",
            "params": {"name": "delete_event", "arguments": {"event_id": ev_a["id"]}},
        },
    )
    assert json.loads(mcp_del_forbidden.json()["result"]["content"][0]["text"])["status"] == "forbidden"

    # User B books an overlapping meeting explicitly flagged (allow_conflict=True)
    r_b = client.post(
        "/events",
        headers=headers_b,
        json={
            "title": "Urgent Client Call",
            "start": "2026-12-15T14:00:00+05:30",
            "end": "2026-12-15T15:00:00+05:30",
            "timezone": "Asia/Kolkata",
            "description": "Discuss production issue",
            "allow_conflict": True,
        },
    )
    assert r_b.status_code == 201
    ev_b = r_b.json()
    assert ev_b["has_conflict"] is True
    assert ev_b["description"] == "Discuss production issue"

    # GET /events flags BOTH overlapping events with has_conflict=True and conflict_with populated
    listing = client.get(
        "/events",
        headers=headers_b,
        params={
            "time_min": "2026-12-15T00:00:00+05:30",
            "time_max": "2026-12-15T23:59:59+05:30",
            "timezone": "Asia/Kolkata",
        },
    )
    assert listing.status_code == 200
    by_id = {e["id"]: e for e in listing.json()["events"]}
    assert by_id[ev_a["id"]]["has_conflict"] is True
    assert by_id[ev_b["id"]]["has_conflict"] is True
    assert ev_b["id"] in by_id[ev_a["id"]]["conflict_event_ids"]
    assert ev_a["id"] in by_id[ev_b["id"]]["conflict_event_ids"]
    assert any("Board Strategy" in label for label in by_id[ev_b["id"]]["conflict_with"])
    assert by_id[ev_a["id"]]["description"] == "Review Q1 roadmap and budget"

    # Both users can coordinate in the shared overlap discussion thread
    m1 = client.post(
        f"/events/{ev_a['id']}/messages",
        headers=headers_b,
        json={
            "text": "My client call is fixed at 2 PM — can you move Board Strategy to 3:30?",
            "related_event_ids": [ev_b["id"]],
        },
    )
    assert m1.status_code == 201
    msg_b = m1.json()

    m2 = client.post(
        f"/events/{ev_b['id']}/messages",
        headers=headers_a,
        json={
            "text": "Sure, please shift yours to 3:30 PM instead and I'll keep 2:30.",
            "related_event_ids": [ev_a["id"]],
        },
    )
    assert m2.status_code == 201

    # Querying from either overlapping event sees the full shared thread
    thread_from_a = client.get(
        f"/events/{ev_a['id']}/messages",
        headers=headers_a,
        params={"related_ids": ev_b["id"]},
    )
    assert thread_from_a.status_code == 200
    assert len(thread_from_a.json()) == 2

    # Only the message author can delete their own coordination note (403 for other user)
    del_other = client.delete(
        f"/events/{ev_a['id']}/messages/{msg_b['id']}",
        headers=headers_a,
    )
    assert del_other.status_code == 403

    del_own = client.delete(
        f"/events/{ev_a['id']}/messages/{msg_b['id']}",
        headers=headers_b,
    )
    assert del_own.status_code == 204

    # User B CAN edit their own event to resolve the overlap -> red conflict clears automatically
    r_b_fix = client.patch(
        f"/events/{ev_b['id']}",
        headers=headers_b,
        json={
            "start": "2026-12-15T15:30:00+05:30",
            "end": "2026-12-15T16:30:00+05:30",
            "timezone": "Asia/Kolkata",
        },
    )
    assert r_b_fix.status_code == 200

    listing_after = client.get(
        "/events",
        headers=headers_a,
        params={
            "time_min": "2026-12-15T00:00:00+05:30",
            "time_max": "2026-12-15T23:59:59+05:30",
            "timezone": "Asia/Kolkata",
        },
    )
    for e in listing_after.json()["events"]:
        assert e["has_conflict"] is False

    # Public read-only reviewer preview returns events with masked personal emails
    pub = client.get(
        "/public/events",
        params={
            "time_min": "2026-12-15T00:00:00+05:30",
            "time_max": "2026-12-15T23:59:59+05:30",
            "timezone": "Asia/Kolkata",
        },
    )
    assert pub.status_code == 200
    assert pub.json()["count"] == 2
    assert all(ev["owner_email"].endswith("@shared-calendar") for ev in pub.json()["events"])


def test_mcp_streamable_http_endpoint_full_lifecycle(test_env):
    client, _service, _gateway = test_env
    headers_a = {"Authorization": "Bearer key-user-a"}
    headers_b = {"Authorization": "Bearer key-user-b"}

    # Unauthenticated request rejected
    unauth = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert unauth.status_code == 401

    # Initialize
    init_resp = client.post(
        "/mcp",
        headers=headers_a,
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}},
    )
    assert init_resp.status_code == 200
    assert init_resp.json()["result"]["serverInfo"]["name"] == "shared-google-calendar-mcp"

    # List tools
    tools_resp = client.post(
        "/mcp",
        headers=headers_a,
        json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    )
    tool_names = {t["name"] for t in tools_resp.json()["result"]["tools"]}
    assert {"get_current_time", "list_events", "check_availability", "create_event", "update_event", "delete_event"} <= tool_names

    # User A creates an event via MCP
    create_a = client.post(
        "/mcp",
        headers=headers_a,
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "create_event",
                "arguments": {
                    "title": "Product Roadmap Sync",
                    "start_time": "2026-12-14T14:30:00+05:30",
                    "end_time": "2026-12-14T15:30:00+05:30",
                    "timezone": "Asia/Kolkata",
                },
            },
        },
    )
    assert create_a.status_code == 200
    payload_a = json.loads(create_a.json()["result"]["content"][0]["text"])
    assert payload_a["status"] == "created"

    # User B hits a conflict via MCP -> gets User A's info + alternative slots
    create_b_conflict = client.post(
        "/mcp",
        headers=headers_b,
        json={
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "create_event",
                "arguments": {
                    "title": "Design Sync",
                    "start_time": "2026-12-14T14:00:00+05:30",
                    "end_time": "2026-12-14T15:00:00+05:30",
                    "timezone": "Asia/Kolkata",
                },
            },
        },
    )
    payload_conflict = json.loads(create_b_conflict.json()["result"]["content"][0]["text"])
    assert payload_conflict["status"] == "conflict"
    assert payload_conflict["conflicts"][0]["owner_name"] == "Alice (User A)"
    assert len(payload_conflict["alternatives"]) >= 2

    # User A reschedules via search_query (voice-command friendly!)
    update_a = client.post(
        "/mcp",
        headers=headers_a,
        json={
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {
                "name": "update_event",
                "arguments": {
                    "search_query": "Product Roadmap",
                    "target_date": "2026-12-14",
                    "start_time": "2026-12-14T16:30:00+05:30",
                    "timezone": "Asia/Kolkata",
                },
            },
        },
    )
    payload_upd = json.loads(update_a.json()["result"]["content"][0]["text"])
    assert payload_upd["status"] == "updated"
    assert "16:30:00" in payload_upd["event"]["start"]
    assert "17:30:00" in payload_upd["event"]["end"]  # Original 1h duration preserved!

    # User A deletes via search_query
    delete_a = client.post(
        "/mcp",
        headers=headers_a,
        json={
            "jsonrpc": "2.0",
            "id": 6,
            "method": "tools/call",
            "params": {
                "name": "delete_event",
                "arguments": {
                    "search_query": "Product Roadmap",
                    "target_date": "2026-12-14",
                },
            },
        },
    )
    payload_del = json.loads(delete_a.json()["result"]["content"][0]["text"])
    assert payload_del["status"] == "deleted"
