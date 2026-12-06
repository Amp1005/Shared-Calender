from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Database
    mongodb_uri: str = ""
    mongodb_db_name: str = "shared_calendar"

    # Google Calendar & OAuth
    google_calendar_id: str = ""
    google_client_id: str = ""
    google_client_secret: str = ""
    google_refresh_token: str = ""

    # Security & Auth
    backend_internal_secret: str = ""
    mcp_api_keys_json: str = "{}"
    mcp_bearer_token: str = ""
    mcp_default_user_email: str = ""
    mcp_default_user_name: str = ""

    # CORS
    cors_origins: str = "http://localhost:3000"

    # Conflict Engine Defaults
    default_timezone: str = "Asia/Kolkata"
    working_hours_start: int = 9
    working_hours_end: int = 18

    @property
    def cors_origin_list(self) -> list[str]:
        origins = [o.strip().rstrip("/") for o in self.cors_origins.split(",") if o.strip()]
        return origins or ["http://localhost:3000"]

    @property
    def mcp_api_keys(self) -> dict[str, dict[str, str]]:
        """Parse MCP_API_KEYS_JSON into {token: {email, name}}."""
        result: dict[str, dict[str, str]] = {}
        raw = (self.mcp_api_keys_json or "").strip()
        if raw:
            try:
                parsed: Any = json.loads(raw)
                if isinstance(parsed, dict):
                    for token, meta in parsed.items():
                        if isinstance(token, str) and token.strip() and isinstance(meta, dict):
                            email = str(meta.get("email", "")).strip().lower()
                            name = str(meta.get("name", "")).strip() or email.split("@")[0]
                            if email:
                                result[token.strip()] = {"email": email, "name": name}
            except json.JSONDecodeError:
                pass

        if self.mcp_bearer_token.strip() and self.mcp_default_user_email.strip():
            email = self.mcp_default_user_email.strip().lower()
            name = self.mcp_default_user_name.strip() or email.split("@")[0]
            result.setdefault(self.mcp_bearer_token.strip(), {"email": email, "name": name})

        return result

    @property
    def email_display_names(self) -> dict[str, str]:
        """Map configured Gmail addresses to their canonical display labels (e.g. User A / User B)."""
        mapping: dict[str, str] = {}
        for meta in self.mcp_api_keys.values():
            email = meta.get("email", "").strip().lower()
            name = meta.get("name", "").strip()
            if email and name:
                mapping[email] = name
        return mapping

    def resolve_display_name(self, email: str, fallback: str = "") -> str:
        """Return configured canonical role label (e.g. 'User A' / 'User B') if mapped, else fallback."""
        normalized = (email or "").strip().lower()
        if normalized in self.email_display_names:
            return self.email_display_names[normalized]
        return (fallback or "").strip() or (normalized.split("@")[0] if normalized else "User")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
