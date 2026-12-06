from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Optional, Protocol
from urllib.parse import quote

import httpx

from app.config import Settings
from app.conflict_engine import parse_iso_datetime, resolve_timezone
from app.database import CalendarDatabase
from app.models import CalendarEvent, UserIdentity

GOOGLE_CALENDAR_API_BASE = "https://www.googleapis.com/calendar/v3"
GOOGLE_TOKEN_URI = "https://oauth2.googleapis.com/token"


class GoogleCalendarApiError(Exception):
    """Raised when Google Calendar API returns a non-success HTTP status."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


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


# Persistent pooled HTTP client for fast keep-alive calls to Google APIs (avoids httplib2 IPv6 stalls)
_google_http_client: Optional[httpx.Client] = None

# Short-lived in-memory access-token cache: email -> (expires_monotonic, access_token, refresh_token)
_TOKEN_CACHE: dict[str, tuple[float, str, Optional[str]]] = {}
_TOKEN_CACHE_TTL_SECONDS = 300.0


def _get_google_http_client() -> httpx.Client:
    global _google_http_client
    if _google_http_client is None or _google_http_client.is_closed:
        _google_http_client = httpx.Client(
            timeout=httpx.Timeout(connect=8.0, read=15.0, write=15.0, pool=8.0),
            limits=httpx.Limits(max_keepalive_connections=10, max_connections=20),
        )
    return _google_http_client


class GoogleCalendarClient:
    """Fast pooled-HTTP Google Calendar API v3 client with per-user OAuth & automatic refresh."""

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

    def _refresh_access_token(
        self,
        refresh_token: str,
        persist_email: Optional[str] = None,
        persist_name: Optional[str] = None,
    ) -> str:
        if not self.settings.google_client_id or not self.settings.google_client_secret:
            raise PermissionError(
                "GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET must be configured to refresh OAuth tokens."
            )

        client = _get_google_http_client()
        resp = client.post(
            GOOGLE_TOKEN_URI,
            data={
                "client_id": self.settings.google_client_id,
                "client_secret": self.settings.google_client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
        )
        if resp.status_code != 200:
            raise PermissionError(
                f"Failed to refresh Google OAuth token (HTTP {resp.status_code}). "
                "Please sign in again via the web frontend."
            )

        payload = resp.json()
        new_token = str(payload.get("access_token") or "").strip()
        if not new_token:
            raise PermissionError("Google OAuth refresh returned no access token.")

        expires_in = int(payload.get("expires_in") or 3600)
        expires_at = int(time.time()) + expires_in
        if persist_email:
            self.db.upsert_user_token(
                email=persist_email,
                name=persist_name or persist_email.split("@")[0],
                access_token=new_token,
                refresh_token=refresh_token,
                expires_at=expires_at,
            )
        return new_token

    def _resolve_access_token(self, user: UserIdentity, force_refresh: bool = False) -> tuple[str, Optional[str], Optional[str], Optional[str]]:
        """Return (access_token, refresh_token, token_owner_email, token_owner_name)."""
        cache_key = user.email.strip().lower()
        now_mono = time.monotonic()

        # If frontend passed a fresh Google OAuth access token directly, use it immediately
        if user.google_access_token and not force_refresh:
            return user.google_access_token, None, cache_key, user.name

        if not force_refresh:
            cached = _TOKEN_CACHE.get(cache_key)
            if cached and cached[0] > now_mono and cached[1]:
                return cached[1], cached[2], cache_key, user.name

        stored = self.db.get_user_token(user.email)
        token_owner_email = cache_key
        token_owner_name = user.name
        refresh_token = (stored or {}).get("refresh_token") or None
        access_token = (stored or {}).get("access_token") or None
        expires_at = (stored or {}).get("expires_at")

        if not access_token and not refresh_token:
            fallback_doc = self.db.get_any_refresh_token()
            if fallback_doc:
                refresh_token = fallback_doc.get("refresh_token")
                access_token = fallback_doc.get("access_token")
                expires_at = fallback_doc.get("expires_at")
                token_owner_email = str(fallback_doc.get("email") or cache_key)
                token_owner_name = str(fallback_doc.get("name") or user.name)
            elif self.settings.google_refresh_token:
                refresh_token = self.settings.google_refresh_token

        if not access_token and not refresh_token:
            raise PermissionError(
                f"No Google OAuth credentials found for {user.email}. "
                "Please sign in once via the web frontend with your Google account so your "
                "Shared Google Calendar OAuth token can be authorized."
            )

        is_expired = bool(expires_at and time.time() >= (int(expires_at) - 60))
        if refresh_token and (force_refresh or not access_token or is_expired):
            access_token = self._refresh_access_token(
                refresh_token=refresh_token,
                persist_email=token_owner_email if stored or token_owner_email != cache_key else None,
                persist_name=token_owner_name,
            )

        if not access_token:
            raise PermissionError(f"Unable to obtain a valid Google access token for {user.email}.")

        if len(_TOKEN_CACHE) > 100:
            _TOKEN_CACHE.clear()
        _TOKEN_CACHE[cache_key] = (now_mono + _TOKEN_CACHE_TTL_SECONDS, access_token, refresh_token)
        return access_token, refresh_token, token_owner_email, token_owner_name

    def _google_request(
        self,
        user: UserIdentity,
        method: str,
        path: str,
        *,
        params: Optional[dict[str, Any]] = None,
        json_body: Optional[dict[str, Any]] = None,
        allow_404: bool = False,
    ) -> Optional[dict[str, Any]]:
        url = f"{GOOGLE_CALENDAR_API_BASE}{path}"
        client = _get_google_http_client()

        for attempt in range(2):
            access_token, refresh_token, owner_email, owner_name = self._resolve_access_token(
                user, force_refresh=(attempt == 1)
            )
            resp = client.request(
                method=method,
                url=url,
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Accept": "application/json",
                },
                params=params,
                json=json_body,
            )

            if resp.status_code == 401 and attempt == 0:
                _TOKEN_CACHE.pop(user.email.strip().lower(), None)
                # Try refreshing via stored refresh token if available
                if not refresh_token:
                    stored = self.db.get_user_token(user.email) or self.db.get_any_refresh_token()
                    refresh_token = (stored or {}).get("refresh_token") or self.settings.google_refresh_token
                    if stored:
                        owner_email = str(stored.get("email") or owner_email or "")
                        owner_name = str(stored.get("name") or owner_name or "")
                if refresh_token:
                    new_tok = self._refresh_access_token(
                        refresh_token=refresh_token,
                        persist_email=owner_email,
                        persist_name=owner_name,
                    )
                    _TOKEN_CACHE[user.email.strip().lower()] = (
                        time.monotonic() + _TOKEN_CACHE_TTL_SECONDS,
                        new_tok,
                        refresh_token,
                    )
                    # Retry immediately with refreshed token
                    resp = client.request(
                        method=method,
                        url=url,
                        headers={
                            "Authorization": f"Bearer {new_tok}",
                            "Accept": "application/json",
                        },
                        params=params,
                        json=json_body,
                    )

            if allow_404 and resp.status_code in (404, 410):
                return None

            if resp.status_code == 204 or not resp.content:
                if 200 <= resp.status_code < 300:
                    return {}

            if 200 <= resp.status_code < 300:
                return resp.json()

            # Surface Google API error message cleanly
            try:
                err_json = resp.json()
                reason = err_json.get("error", {}).get("message") or resp.text
            except Exception:
                reason = resp.text or f"HTTP {resp.status_code}"
            raise GoogleCalendarApiError(resp.status_code, str(reason))

        raise GoogleCalendarApiError(502, "Google Calendar API request failed.")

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

    def list_events(
        self,
        user: UserIdentity,
        time_min_utc: datetime,
        time_max_utc: datetime,
        target_timezone: str,
        existing_metadata: dict[str, dict[str, Any]],
    ) -> list[CalendarEvent]:
        cal_id = quote(self._ensure_calendar_id(), safe="")
        items: list[dict[str, Any]] = []
        page_token: Optional[str] = None

        while True:
            params: dict[str, Any] = {
                "timeMin": time_min_utc.astimezone(timezone.utc).isoformat(),
                "timeMax": time_max_utc.astimezone(timezone.utc).isoformat(),
                "singleEvents": "true",
                "orderBy": "startTime",
                "maxResults": 250,
            }
            if page_token:
                params["pageToken"] = page_token

            resp = self._google_request(user, "GET", f"/calendars/{cal_id}/events", params=params) or {}
            items.extend(resp.get("items", []))
            page_token = resp.get("nextPageToken")
            if not page_token:
                break

        parsed: list[CalendarEvent] = []
        for raw in items:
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
        cal_id = quote(self._ensure_calendar_id(), safe="")
        ev_id = quote(event_id, safe="")
        raw = self._google_request(
            user,
            "GET",
            f"/calendars/{cal_id}/events/{ev_id}",
            allow_404=True,
        )
        if raw is None:
            return None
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
        cal_id = quote(self._ensure_calendar_id(), safe="")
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

        created = self._google_request(user, "POST", f"/calendars/{cal_id}/events", json_body=body)
        if not created:
            raise RuntimeError("Google Calendar returned an empty event after creation.")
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
        cal_id = quote(self._ensure_calendar_id(), safe="")
        ev_id = quote(event_id, safe="")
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

        updated = self._google_request(
            user,
            "PATCH",
            f"/calendars/{cal_id}/events/{ev_id}",
            json_body=body,
        )
        if not updated:
            raise RuntimeError("Google Calendar returned an empty event after update.")
        parsed = self._parse_google_event(updated, canonical_tz)
        if parsed is None:
            raise RuntimeError("Google Calendar returned an empty event after update.")
        return parsed

    def delete_event(self, user: UserIdentity, event_id: str) -> None:
        cal_id = quote(self._ensure_calendar_id(), safe="")
        ev_id = quote(event_id, safe="")
        self._google_request(
            user,
            "DELETE",
            f"/calendars/{cal_id}/events/{ev_id}",
            allow_404=True,
        )
