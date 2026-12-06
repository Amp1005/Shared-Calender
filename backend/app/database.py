from __future__ import annotations

import base64
import hashlib
from datetime import datetime, timezone
from typing import Any, Optional
from uuid import uuid4

import certifi
from cryptography.fernet import Fernet, InvalidToken
from pymongo import ASCENDING, DESCENDING, MongoClient, UpdateOne
from pymongo.database import Database

from app.config import Settings
from app.conflict_engine import parse_iso_datetime
from app.models import (
    CalendarEvent,
    ConflictDetailResponse,
    ConflictLogEntry,
    OverlapMessage,
)

_ENC_PREFIX = "enc:"


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _to_utc_iso(dt_str: str, tz_name: str) -> str:
    try:
        return parse_iso_datetime(dt_str, tz_name).astimezone(timezone.utc).isoformat()
    except ValueError:
        return dt_str


class _TokenCipher:
    """Transparent symmetric encryption for OAuth tokens stored at rest in MongoDB."""

    def __init__(self, secret: str) -> None:
        cleaned = (secret or "").strip()
        if cleaned:
            digest = hashlib.sha256(cleaned.encode("utf-8")).digest()
            self._fernet: Optional[Fernet] = Fernet(base64.urlsafe_b64encode(digest))
        else:
            self._fernet = None

    def encrypt(self, value: Optional[str]) -> Optional[str]:
        if not value or not self._fernet:
            return value
        if value.startswith(_ENC_PREFIX):
            return value
        token = self._fernet.encrypt(value.encode("utf-8")).decode("utf-8")
        return f"{_ENC_PREFIX}{token}"

    def decrypt(self, value: Optional[str]) -> Optional[str]:
        if not value or not value.startswith(_ENC_PREFIX):
            return value
        if not self._fernet:
            return None
        try:
            raw = value[len(_ENC_PREFIX) :].encode("utf-8")
            return self._fernet.decrypt(raw).decode("utf-8")
        except InvalidToken:
            return None


class CalendarDatabase:
    """MongoDB Atlas repository for event metadata, conflict audit logs, and user OAuth tokens."""

    def __init__(self, db: Database[Any], encryption_secret: str = "") -> None:
        self.db = db
        self.events = db["events"]
        self.conflict_logs = db["conflict_logs"]
        self.user_tokens = db["user_tokens"]
        self.overlap_messages = db["overlap_messages"]
        self._cipher = _TokenCipher(encryption_secret)
        self._ensure_indexes()

    def _ensure_indexes(self) -> None:
        try:
            self.events.create_index([("google_event_id", ASCENDING)], unique=True)
            self.events.create_index([("start_utc", ASCENDING)])
            self.conflict_logs.create_index([("created_at", DESCENDING)])
            self.user_tokens.create_index([("email", ASCENDING)], unique=True)
            self.overlap_messages.create_index([("event_ids", ASCENDING)])
            self.overlap_messages.create_index([("created_at", ASCENDING)])
        except Exception:
            # Avoid failing cold start if index creation races or runs on limited privileges
            pass

    def ping(self) -> bool:
        try:
            self.db.command("ping")
            return True
        except Exception:
            return False

    # ------------------------------------------------------------------
    # Event Metadata CRUD & Reconciliation
    # ------------------------------------------------------------------
    def _event_doc(self, event: CalendarEvent, now: str) -> dict[str, Any]:
        return {
            "google_event_id": event.id,
            "title": event.title,
            "description": event.description,
            "start": event.start,
            "end": event.end,
            "start_utc": _to_utc_iso(event.start, event.timezone),
            "end_utc": _to_utc_iso(event.end, event.timezone),
            "timezone": event.timezone,
            "owner_email": event.owner_email.lower(),
            "owner_name": event.owner_name,
            "source": event.source,
            "html_link": event.html_link,
            "is_all_day": event.is_all_day,
            "transparency": event.transparency,
            "updated_at": event.updated_at or now,
            "synced_at": now,
        }

    def upsert_event(self, event: CalendarEvent) -> None:
        now = _utc_now_iso()
        doc = self._event_doc(event, now)
        self.events.update_one(
            {"google_event_id": event.id},
            {"$set": doc, "$setOnInsert": {"created_at": event.created_at or now}},
            upsert=True,
        )

    def get_event_metadata(self, event_id: str) -> Optional[dict[str, Any]]:
        return self.events.find_one({"google_event_id": event_id}, {"_id": 0})

    def get_events_metadata_map(self, event_ids: list[str]) -> dict[str, dict[str, Any]]:
        if not event_ids:
            return {}
        cursor = self.events.find({"google_event_id": {"$in": event_ids}}, {"_id": 0})
        return {doc["google_event_id"]: doc for doc in cursor}

    def sync_events_window(
        self,
        events: list[CalendarEvent],
        window_start_iso: Optional[str] = None,
        window_end_iso: Optional[str] = None,
    ) -> None:
        """Batch-upsert live Google Calendar events (1 DB round-trip) and prune externally deleted events."""
        now = _utc_now_iso()
        active_ids: list[str] = []
        ops: list[UpdateOne] = []

        for ev in events:
            active_ids.append(ev.id)
            doc = self._event_doc(ev, now)
            ops.append(
                UpdateOne(
                    {"google_event_id": ev.id},
                    {"$set": doc, "$setOnInsert": {"created_at": ev.created_at or now}},
                    upsert=True,
                )
            )

        if ops:
            try:
                self.events.bulk_write(ops, ordered=False)
            except TypeError:
                # Compatibility fallback for older mock drivers (e.g., mongomock + pymongo >= 4.20)
                for ev in events:
                    self.upsert_event(ev)

        if window_start_iso and window_end_iso:
            query: dict[str, Any] = {
                "start_utc": {"$gte": window_start_iso, "$lte": window_end_iso},
            }
            if active_ids:
                query["google_event_id"] = {"$nin": active_ids}
            self.events.delete_many(query)

    def delete_event(self, event_id: str) -> None:
        self.events.delete_one({"google_event_id": event_id})

    # ------------------------------------------------------------------
    # Conflict Audit Logs
    # ------------------------------------------------------------------
    def log_conflict(
        self,
        attempted_by_email: str,
        attempted_by_name: str,
        attempted_title: str,
        action: str,
        source: str,
        detail: ConflictDetailResponse,
    ) -> ConflictLogEntry:
        entry = ConflictLogEntry(
            id=str(uuid4()),
            attempted_by_email=attempted_by_email.lower(),
            attempted_by_name=attempted_by_name,
            attempted_title=attempted_title,
            requested_start=detail.requested_start,
            requested_end=detail.requested_end,
            timezone=detail.timezone,
            action="create" if action == "create" else "update",
            source="mcp" if source == "mcp" else "web",
            conflicting_events=detail.conflicts,
            suggested_alternatives=detail.alternatives,
            created_at=_utc_now_iso(),
        )
        self.conflict_logs.insert_one(entry.model_dump())
        return entry

    def count_conflict_logs(self) -> int:
        try:
            return int(self.conflict_logs.count_documents({}))
        except Exception:
            return 0

    def list_conflict_logs(self, limit: int = 25) -> list[ConflictLogEntry]:
        cursor = self.conflict_logs.find({}, {"_id": 0}).sort("created_at", DESCENDING).limit(limit)
        return [ConflictLogEntry(**doc) for doc in cursor]

    # ------------------------------------------------------------------
    # Overlap Discussion Notes (Human-to-Human Coordination per Overlap)
    # ------------------------------------------------------------------
    def create_overlap_message(
        self,
        event_ids: list[str],
        author_email: str,
        author_name: str,
        text: str,
    ) -> OverlapMessage:
        unique_ids = sorted({eid.strip() for eid in event_ids if eid and eid.strip()})
        entry = OverlapMessage(
            id=str(uuid4()),
            event_ids=unique_ids,
            author_email=author_email.strip().lower(),
            author_name=author_name.strip() or author_email.split("@")[0],
            text=text.strip(),
            created_at=_utc_now_iso(),
        )
        self.overlap_messages.insert_one(entry.model_dump())
        return entry

    def list_overlap_messages(self, event_ids: list[str], limit: int = 50) -> list[OverlapMessage]:
        unique_ids = [eid.strip() for eid in event_ids if eid and eid.strip()]
        if not unique_ids:
            return []
        cursor = (
            self.overlap_messages.find({"event_ids": {"$in": unique_ids}}, {"_id": 0})
            .sort("created_at", ASCENDING)
            .limit(limit)
        )
        return [OverlapMessage(**doc) for doc in cursor]

    def get_overlap_message(self, message_id: str) -> Optional[OverlapMessage]:
        doc = self.overlap_messages.find_one({"id": message_id}, {"_id": 0})
        return OverlapMessage(**doc) if doc else None

    def delete_overlap_message(self, message_id: str) -> bool:
        res = self.overlap_messages.delete_one({"id": message_id})
        return res.deleted_count > 0

    # ------------------------------------------------------------------
    # User OAuth Tokens (Encrypted at Rest in MongoDB)
    # ------------------------------------------------------------------
    def _decrypt_token_doc(self, doc: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
        if not doc:
            return None
        decrypted = dict(doc)
        if decrypted.get("access_token"):
            decrypted["access_token"] = self._cipher.decrypt(str(decrypted["access_token"]))
        if decrypted.get("refresh_token"):
            decrypted["refresh_token"] = self._cipher.decrypt(str(decrypted["refresh_token"]))
        return decrypted

    def upsert_user_token(
        self,
        email: str,
        name: str,
        picture: Optional[str] = None,
        access_token: Optional[str] = None,
        refresh_token: Optional[str] = None,
        expires_at: Optional[int] = None,
    ) -> None:
        normalized_email = email.strip().lower()
        update_fields: dict[str, Any] = {
            "email": normalized_email,
            "name": name.strip() or normalized_email.split("@")[0],
            "updated_at": _utc_now_iso(),
        }
        if picture:
            update_fields["picture"] = picture
        if access_token:
            update_fields["access_token"] = self._cipher.encrypt(access_token)
        if refresh_token:
            update_fields["refresh_token"] = self._cipher.encrypt(refresh_token)
        if expires_at is not None:
            update_fields["expires_at"] = expires_at

        self.user_tokens.update_one(
            {"email": normalized_email},
            {"$set": update_fields, "$setOnInsert": {"created_at": _utc_now_iso()}},
            upsert=True,
        )

    def get_user_token(self, email: str) -> Optional[dict[str, Any]]:
        doc = self.user_tokens.find_one({"email": email.strip().lower()}, {"_id": 0})
        return self._decrypt_token_doc(doc)

    def get_any_refresh_token(self) -> Optional[dict[str, Any]]:
        """Fallback to any user who has authorized access to the shared calendar."""
        doc = self.user_tokens.find_one(
            {"refresh_token": {"$exists": True, "$nin": [None, ""]}},
            {"_id": 0},
            sort=[("updated_at", DESCENDING)],
        )
        return self._decrypt_token_doc(doc)

    def list_known_users(self) -> list[dict[str, str]]:
        users: dict[str, dict[str, str]] = {}
        for doc in self.user_tokens.find({}, {"_id": 0, "email": 1, "name": 1, "picture": 1}):
            email = doc.get("email", "").lower()
            if email:
                users[email] = {
                    "email": email,
                    "name": doc.get("name") or email.split("@")[0],
                    "picture": doc.get("picture") or "",
                }
        return list(users.values())


_mongo_client: Optional[MongoClient[Any]] = None
_db_instance: Optional[CalendarDatabase] = None


def get_database(settings: Settings) -> CalendarDatabase:
    global _mongo_client, _db_instance
    if _db_instance is not None:
        return _db_instance

    if not settings.mongodb_uri:
        raise RuntimeError(
            "MONGODB_URI is not configured. Set it in backend/.env or Vercel environment variables."
        )

    # Tuned for Vercel Serverless Functions (small pool, explicit CA bundle, fast timeouts)
    _mongo_client = MongoClient(
        settings.mongodb_uri,
        tlsCAFile=certifi.where(),
        maxPoolSize=10,
        minPoolSize=0,
        serverSelectionTimeoutMS=5000,
        connectTimeoutMS=5000,
        socketTimeoutMS=10000,
    )
    _db_instance = CalendarDatabase(
        _mongo_client[settings.mongodb_db_name],
        encryption_secret=settings.backend_internal_secret,
    )
    return _db_instance
