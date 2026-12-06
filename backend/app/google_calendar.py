from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional, Protocol

from google.auth.transport.requests import Request as GoogleAuthRequest
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from app.config import Settings
from app.conflict_engine import parse_iso_datetime, resolve_timezone
from app.database import CalendarDatabase
from app.models import CalendarEvent, UserIdentity

GOOGLE_TOKEN_URI = "https://oauth2.googleapis.com/token"
CALENDAR_SCOPES = [
    "https://www.googleapis.com/auth/calendar.events",
    "https://www.googleapis.com/auth/calendar.readonly",
]


class CalendarGateway(Protocol):
    """Protocol for Google Calendar backend integration (mockable in tests)."""

    def list_events(
        self,
        user: UserIdentity,
        time_min_utc: datetime,
        time_max_utc: datetime,
        target_timezone: str,
        existing_metadata: dict[str, dict[str, Any]],
    ) -> list[CalendarEvent]: ...

    def get_event(
        self,
        user: UserIdentity,
        event_id: str,
        target_timezone: str,
        existing_metadata: Optional[dict[str, Any]] = None,
    ) -> Optional[CalendarEvent]: ...

    def create_event(
        self,
        user: UserIdentity,
        title: str,
        start_dt: datetime,
        end_dt: datetime,
        tz_name: str,
        description: str,
        source: str,
    ) -> CalendarEvent: ...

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
    ) -> CalendarEvent: ...

    def delete_event(self, user: UserIdentity, event_id: str) -> None: ...


class GoogleCalendarClient:
    """Google Calendar API v3 client with per-user OAuth credentials & automatic refresh."""

    def __init__(self, settings: Settings, db: CalendarDatabase) -> None:
        self.settings = settings
        self.db = db

    def _ensure_calendar_id(self) -> str:
        cal_id = (self.settings.google_calendar_id or "").strip()
        if not cal_id:
            raise RuntimeError(
                "GOOGLE_CALENDAR_ID is not configured. Set it to your Shared Google Calendar ID."
            )
        return cal_id

    def _build_credentials(self, user: UserIdentity) -> Credentials:
        stored = self.db.get_user_token(user.email)
        refresh_token = (stored or {}).get("refresh_token") or None
        access_token = user.google_access_token or (stored or {}).get("access_token") or None

        # If this MCP user hasn't signed into the web app yet, fall back to another authorized
        # shared-calendar user's refresh token or env GOOGLE_REFRESH_TOKEN so MCP still works
        # while attribution metadata still records `user.email` and `user.name`.
        if not access_token and not refresh_token:
            fallback_doc = self.db.get_any_refresh_token()
            if fallback_doc:
                refresh_token = fallback_doc.get("refresh_token")
                access_token = fallback_doc.get("access_token")
            elif self.settings.google_refresh_token:
                refresh_token = self.settings.google_refresh_token

        if not access_token and not refresh_token:
            raise PermissionError(
                f"No Google OAuth credentials found for {user.email}. "
                "Please sign in once via the web frontend with your Google account so your "
                "Shared Google Calendar OAuth token can be authorized."
            )

        creds = Credentials(
            token=access_token,
            refresh_token=refresh_token,
            token_uri=GOOGLE_TOKEN_URI,
            client_id=self.settings.google_client_id or None,
            client_secret=self.settings.google_client_secret or None,
            scopes=CALENDAR_SCOPES,
        )

        # Refresh if we have a refresh_token and either no access_token or expired
        if refresh_token and (not creds.token or creds.expired):
            creds.refresh(GoogleAuthRequest())
            if stored and stored.get("refresh_token") == refresh_token:
                self.db.upsert_user_token(
                    email=user.email,
                    name=user.name,
                    access_token=creds.token,
                    refresh_token=refresh_token,
                )

        return creds

    def _service(self, user: UserIdentity) -> Any:
        creds = self._build_credentials(user)
        return build("calendar", "v3", credentials=creds, cache_discovery=False)

    def _parse_google_event(
        self,
        raw: dict[str, Any],
        target_timezone: str,
        stored_meta: Optional[dict[str, Any]] = None,
    ) -> Optional[CalendarEvent]:
        if raw.get("status") == "cancelled":
            return None

        canonical_tz, tz = resolve_timezone(target_timezone)
        start_obj = raw.get("start") or {}
        end_obj = raw.get("end") or {}

        is_all_day = "date" in start_obj and "dateTime" not in start_obj
        event_tz = start_obj.get("timeZone") or canonical_tz

        if is_all_day:
            raw_start = start_obj.get("date", "")
            raw_end = end_obj.get("date", "")
            start_dt = parse_iso_datetime(raw_start, event_tz).astimezone(tz)
            end_dt = parse_iso_datetime(raw_end, event_tz).astimezone(tz)
        else:
            raw_start = start_obj.get("dateTime", "")
            raw_end = end_obj.get("dateTime", "")
            if not raw_start or not raw_end:
                return None
            start_dt = parse_iso_datetime(raw_start, event_tz).astimezone(tz)
            end_dt = parse_iso_datetime(raw_end, event_tz).astimezone(tz)

        ext_shared = (raw.get("extendedProperties") or {}).get("shared") or {}
        creator = raw.get("creator") or {}
        organizer = raw.get("organizer") or {}

        owner_email = (
            ext_shared.get("app_creator_email")
            or (stored_meta or {}).get("owner_email")
            or creator.get("email")
            or organizer.get("email")
            or "unknown@calendar.google.com"
        ).strip().lower()

        raw_owner_name = (
            ext_shared.get("app_creator_name")
            or (stored_meta or {}).get("owner_name")
            or creator.get("displayName")
            or organizer.get("displayName")
            or owner_email.split("@")[0]
        ).strip()
        owner_name = self.settings.resolve_display_name(owner_email, raw_owner_name)

        raw_source = ext_shared.get("app_source") or (stored_meta or {}).get("source") or "google_calendar"
        source = raw_source if raw_source in ("web", "mcp", "google_calendar") else "google_calendar"

        # All-day events default to transparent unless explicitly opaque
        transparency = raw.get("transparency") or ("transparent" if is_all_day else "opaque")

        return CalendarEvent(
            id=str(raw["id"]),
            title=str(raw.get("summary") or "(No title)"),
            description=str(raw.get("description") or ""),
            start=start_dt.isoformat(),
            end=end_dt.isoformat(),
            timezone=canonical_tz,
            owner_email=owner_email,
            owner_name=owner_name,
            source=source,  # type: ignore[arg-type]
            html_link=raw.get("htmlLink"),
            created_at=raw.get("created"),
            updated_at=raw.get("updated"),
            is_all_day=is_all_day,
            transparency=transparency,
        )

    def _execute_with_refresh_retry(self, user: UserIdentity, fn: Any) -> Any:
        try:
            service = self._service(user)
            return fn(service)
        except HttpError as exc:
            if exc.resp is not None and exc.resp.status == 401:
                # Try one forced refresh if stored refresh token exists
                stored = self.db.get_user_token(user.email) or self.db.get_any_refresh_token()
                refresh_token = (stored or {}).get("refresh_token") or self.settings.google_refresh_token
                if refresh_token:
                    creds = Credentials(
                        token=None,
                        refresh_token=refresh_token,
                        token_uri=GOOGLE_TOKEN_URI,
                        client_id=self.settings.google_client_id or None,
                        client_secret=self.settings.google_client_secret or None,
                        scopes=CALENDAR_SCOPES,
                    )
                    creds.refresh(GoogleAuthRequest())
                    if stored and stored.get("email"):
                        self.db.upsert_user_token(
                            email=stored["email"],
                            name=stored.get("name", stored["email"].split("@")[0]),
                            access_token=creds.token,
                            refresh_token=refresh_token,
                        )
                    service = build("calendar", "v3", credentials=creds, cache_discovery=False)
                    return fn(service)
            raise

    def list_events(
        self,
        user: UserIdentity,
        time_min_utc: datetime,
        time_max_utc: datetime,
        target_timezone: str,
        existing_metadata: dict[str, dict[str, Any]],
    ) -> list[CalendarEvent]:
        calendar_id = self._ensure_calendar_id()

        def _fetch(service: Any) -> list[dict[str, Any]]:
            items: list[dict[str, Any]] = []
            page_token: Optional[str] = None
            while True:
                resp = (
                    service.events()
                    .list(
                        calendarId=calendar_id,
                        timeMin=time_min_utc.astimezone(timezone.utc).isoformat(),
                        timeMax=time_max_utc.astimezone(timezone.utc).isoformat(),
                        singleEvents=True,
                        orderBy="startTime",
                        maxResults=250,
                        pageToken=page_token,
                    )
                    .execute()
                )
                items.extend(resp.get("items", []))
                page_token = resp.get("nextPageToken")
                if not page_token:
                    break
            return items

        raw_items = self._execute_with_refresh_retry(user, _fetch)
        parsed: list[CalendarEvent] = []
        for raw in raw_items:
            ev_id = str(raw.get("id", ""))
            ev = self._parse_google_event(raw, target_timezone, existing_metadata.get(ev_id))
            if ev is not None:
                parsed.append(ev)
        return parsed

    def get_event(
        self,
        user: UserIdentity,
        event_id: str,
        target_timezone: str,
        existing_metadata: Optional[dict[str, Any]] = None,
    ) -> Optional[CalendarEvent]:
        calendar_id = self._ensure_calendar_id()

        def _fetch_one(service: Any) -> dict[str, Any]:
            return service.events().get(calendarId=calendar_id, eventId=event_id).execute()

        try:
            raw = self._execute_with_refresh_retry(user, _fetch_one)
        except HttpError as exc:
            if exc.resp is not None and exc.resp.status in (404, 410):
                return None
            raise

        return self._parse_google_event(raw, target_timezone, existing_metadata)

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
        calendar_id = self._ensure_calendar_id()
        canonical_tz, tz = resolve_timezone(tz_name)
        s_local = start_dt.astimezone(tz)
        e_local = end_dt.astimezone(tz)

        body = {
            "summary": title,
            "description": description,
            "start": {"dateTime": s_local.isoformat(), "timeZone": canonical_tz},
            "end": {"dateTime": e_local.isoformat(), "timeZone": canonical_tz},
            "extendedProperties": {
                "shared": {
                    "app_creator_email": user.email.lower(),
                    "app_creator_name": user.name,
                    "app_source": source,
                }
            },
        }

        def _insert(service: Any) -> dict[str, Any]:
            return service.events().insert(calendarId=calendar_id, body=body).execute()

        created = self._execute_with_refresh_retry(user, _insert)
        parsed = self._parse_google_event(created, canonical_tz)
        if parsed is None:
            raise RuntimeError("Google Calendar returned an empty event after creation.")
        return parsed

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
        calendar_id = self._ensure_calendar_id()
        canonical_tz, tz = resolve_timezone(tz_name)
        s_local = start_dt.astimezone(tz)
        e_local = end_dt.astimezone(tz)

        owner_email = (existing_owner_email or user.email).lower()
        owner_name = existing_owner_name or user.name

        body = {
            "summary": title,
            "description": description,
            "start": {"dateTime": s_local.isoformat(), "timeZone": canonical_tz},
            "end": {"dateTime": e_local.isoformat(), "timeZone": canonical_tz},
            "extendedProperties": {
                "shared": {
                    "app_creator_email": owner_email,
                    "app_creator_name": owner_name,
                    "app_last_editor_email": user.email.lower(),
                    "app_last_editor_name": user.name,
                    "app_source": source,
                }
            },
        }

        def _patch(service: Any) -> dict[str, Any]:
            return service.events().patch(calendarId=calendar_id, eventId=event_id, body=body).execute()

        updated = self._execute_with_refresh_retry(user, _patch)
        parsed = self._parse_google_event(updated, canonical_tz)
        if parsed is None:
            raise RuntimeError("Google Calendar returned an empty event after update.")
        return parsed

    def delete_event(self, user: UserIdentity, event_id: str) -> None:
        calendar_id = self._ensure_calendar_id()

        def _delete(service: Any) -> None:
            service.events().delete(calendarId=calendar_id, eventId=event_id).execute()

        try:
            self._execute_with_refresh_retry(user, _delete)
        except HttpError as exc:
            if exc.resp is not None and exc.resp.status in (404, 410):
                return
            raise
