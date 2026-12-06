from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator


class UserIdentity(BaseModel):
    email: str
    name: str
    picture: Optional[str] = None
    auth_source: Literal["google_oauth", "mcp_api_key"] = "google_oauth"
    google_access_token: Optional[str] = Field(default=None, exclude=True)


class EventCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=250)
    start: str = Field(..., description="ISO-8601 start datetime")
    end: str = Field(..., description="ISO-8601 end datetime")
    timezone: str = Field(default="Asia/Kolkata", description="IANA timezone name")
    description: str = Field(default="", max_length=4000)
    allow_conflict: bool = Field(
        default=False,
        description="If true, allows booking an overlapping slot and flags it as a conflict.",
    )

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Title cannot be empty")
        return cleaned


class EventUpdateRequest(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=250)
    start: Optional[str] = None
    end: Optional[str] = None
    timezone: Optional[str] = None
    description: Optional[str] = Field(default=None, max_length=4000)
    allow_conflict: bool = Field(
        default=False,
        description="If true, allows rescheduling into an overlapping slot and flags it as a conflict.",
    )

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Title cannot be empty")
        return cleaned


class ConflictCheckRequest(BaseModel):
    start: str
    end: str
    timezone: str = "Asia/Kolkata"
    exclude_event_id: Optional[str] = None


class CalendarEvent(BaseModel):
    id: str
    title: str
    description: str = ""
    start: str
    end: str
    timezone: str = "Asia/Kolkata"
    owner_email: str
    owner_name: str
    source: Literal["web", "mcp", "google_calendar"] = "google_calendar"
    html_link: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    is_all_day: bool = False
    transparency: str = "opaque"
    has_conflict: bool = False
    conflict_with: list[str] = Field(default_factory=list)
    conflict_event_ids: list[str] = Field(default_factory=list)


class OverlapMessageCreate(BaseModel):
    text: str = Field(..., min_length=1, max_length=600)
    related_event_ids: list[str] = Field(default_factory=list)

    @field_validator("text")
    @classmethod
    def clean_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Message cannot be empty")
        return cleaned


class OverlapMessage(BaseModel):
    id: str
    event_ids: list[str]
    author_email: str
    author_name: str
    text: str
    created_at: str


class ConflictingEventInfo(BaseModel):
    event_id: str
    title: str
    owner_name: str
    owner_email: str
    start: str
    end: str
    formatted_range: str


class AlternativeSlot(BaseModel):
    start: str
    end: str
    timezone: str
    label: str
    same_day: bool = True


class ConflictDetailResponse(BaseModel):
    conflict: bool
    message: str
    conflicts: list[ConflictingEventInfo] = Field(default_factory=list)
    alternatives: list[AlternativeSlot] = Field(default_factory=list)
    working_hours: str
    requested_start: str
    requested_end: str
    timezone: str


class ConflictLogEntry(BaseModel):
    id: str
    attempted_by_email: str
    attempted_by_name: str
    attempted_title: str
    requested_start: str
    requested_end: str
    timezone: str
    action: Literal["create", "update"]
    source: Literal["web", "mcp"]
    conflicting_events: list[ConflictingEventInfo]
    suggested_alternatives: list[AlternativeSlot]
    created_at: str


class TokenSyncRequest(BaseModel):
    email: str
    name: str
    picture: Optional[str] = None
    access_token: Optional[str] = None
    refresh_token: Optional[str] = None
    expires_at: Optional[int] = None


class EventListResponse(BaseModel):
    events: list[CalendarEvent]
    calendar_id: str
    timezone: str
    synced_at: str
    count: int
    conflict_count: int = 0
    current_user_name: Optional[str] = None


class DeleteEventResponse(BaseModel):
    deleted: bool
    event_id: str
    title: Optional[str] = None
    message: str


class HealthResponse(BaseModel):
    status: str
    database: str
    google_calendar_configured: bool
    timestamp: str = Field(default_factory=lambda: datetime.utcnow().isoformat() + "Z")
