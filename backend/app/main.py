from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from fastapi import Depends, FastAPI, HTTPException, Query, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from googleapiclient.errors import HttpError
from pymongo.errors import PyMongoError

from app.auth import get_current_user, verify_internal_secret
from app.config import Settings, get_settings
from app.database import CalendarDatabase, get_database
from app.google_calendar import GoogleCalendarClient
from app.mcp_http import build_mcp_router
from app.models import (
    CalendarEvent,
    ConflictCheckRequest,
    ConflictDetailResponse,
    ConflictLogEntry,
    DeleteEventResponse,
    EventCreateRequest,
    EventListResponse,
    EventUpdateRequest,
    HealthResponse,
    OverlapMessage,
    OverlapMessageCreate,
    TokenSyncRequest,
    UserIdentity,
)
from app.service import (
    CalendarService,
    EventConflictError,
    EventNotFoundError,
    EventPermissionError,
)


def create_service(settings: Optional[Settings] = None) -> CalendarService:
    cfg = settings or get_settings()
    db = get_database(cfg)
    gateway = GoogleCalendarClient(cfg, db)
    return CalendarService(cfg, db, gateway)


def get_calendar_service() -> CalendarService:
    return create_service()


def create_app(service_provider=get_calendar_service) -> FastAPI:
    settings = get_settings()

    app = FastAPI(
        title="Shared Google Calendar API",
        description=(
            "Multi-User Shared Google Calendar Backend with Real-Time Timezone-Aware "
            "Conflict Detection, Smart Alternative Slot Computation, MongoDB Atlas Sync, "
            "and Remote Streamable HTTP MCP (/mcp)."
        ),
        version="1.0.0",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["*"],
    )

    # Mount Remote Streamable HTTP MCP endpoint at /mcp
    app.include_router(build_mcp_router(service_provider))

    @app.exception_handler(PyMongoError)
    async def pymongo_exception_handler(_request: Request, _exc: PyMongoError) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "detail": (
                    "Could not reach MongoDB Atlas. Check Atlas Network Access IP whitelist "
                    "(allow 0.0.0.0/0 for dynamic IPs and Vercel) and retry."
                )
            },
        )

    @app.get("/", tags=["System"])
    def root() -> dict[str, str]:
        return {
            "service": "Shared Google Calendar API",
            "docs": "/docs",
            "health": "/health",
            "mcp_endpoint": "/mcp",
        }

    @app.get("/health", response_model=HealthResponse, tags=["System"])
    def health() -> HealthResponse:
        cfg = get_settings()
        db_status = "unconfigured"
        if cfg.mongodb_uri:
            try:
                db: CalendarDatabase = get_database(cfg)
                db_status = "connected" if db.ping() else "unreachable"
            except Exception as exc:
                db_status = f"error: {type(exc).__name__}"
        return HealthResponse(
            status="ok",
            database=db_status,
            google_calendar_configured=bool(cfg.google_calendar_id),
            timestamp=datetime.now(timezone.utc).isoformat(),
        )

    @app.get("/auth/me", response_model=UserIdentity, tags=["Auth"])
    def auth_me(user: UserIdentity = Depends(get_current_user)) -> UserIdentity:
        return user

    @app.post(
        "/auth/sync-token",
        status_code=status.HTTP_204_NO_CONTENT,
        tags=["Auth"],
        dependencies=[Depends(verify_internal_secret)],
    )
    def sync_user_token(
        payload: TokenSyncRequest,
        service: CalendarService = Depends(service_provider),
    ) -> None:
        service.db.upsert_user_token(
            email=payload.email,
            name=payload.name,
            picture=payload.picture,
            access_token=payload.access_token,
            refresh_token=payload.refresh_token,
            expires_at=payload.expires_at,
        )

    @app.get("/public/events", response_model=EventListResponse, tags=["Public Preview"])
    def list_public_preview_events(
        time_min: Optional[str] = Query(default=None, description="ISO-8601 start range"),
        time_max: Optional[str] = Query(default=None, description="ISO-8601 end range"),
        tz: Optional[str] = Query(default=None, alias="timezone", description="IANA timezone"),
        service: CalendarService = Depends(service_provider),
    ) -> EventListResponse:
        try:
            return service.list_public_preview_events(
                time_min=time_min,
                time_max=time_max,
                tz_name=tz,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Preview unavailable until at least one calendar member signs in.",
            ) from exc
        except HttpError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Google Calendar API error: {exc._get_reason() if hasattr(exc, '_get_reason') else str(exc)}",
            ) from exc

    @app.get("/events", response_model=EventListResponse, tags=["Events"])
    def list_events(
        time_min: Optional[str] = Query(default=None, description="ISO-8601 start range"),
        time_max: Optional[str] = Query(default=None, description="ISO-8601 end range"),
        tz: Optional[str] = Query(default=None, alias="timezone", description="IANA timezone"),
        user: UserIdentity = Depends(get_current_user),
        service: CalendarService = Depends(service_provider),
    ) -> EventListResponse:
        try:
            return service.list_events(
                user=user,
                time_min=time_min,
                time_max=time_max,
                tz_name=tz,
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
        except HttpError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Google Calendar API error: {exc._get_reason() if hasattr(exc, '_get_reason') else str(exc)}",
            ) from exc

    @app.get("/events/{event_id}", response_model=CalendarEvent, tags=["Events"])
    def get_event(
        event_id: str,
        tz: Optional[str] = Query(default=None, alias="timezone", description="IANA timezone"),
        user: UserIdentity = Depends(get_current_user),
        service: CalendarService = Depends(service_provider),
    ) -> CalendarEvent:
        try:
            return service.get_event(user=user, event_id=event_id, tz_name=tz)
        except EventNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
        except HttpError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Google Calendar API error: {exc._get_reason() if hasattr(exc, '_get_reason') else str(exc)}",
            ) from exc

    @app.post("/events/check-conflicts", response_model=ConflictDetailResponse, tags=["Events"])
    def check_conflicts(
        payload: ConflictCheckRequest,
        user: UserIdentity = Depends(get_current_user),
        service: CalendarService = Depends(service_provider),
    ) -> ConflictDetailResponse:
        try:
            return service.check_conflicts(user=user, req=payload)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
        except HttpError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Google Calendar API error: {exc._get_reason() if hasattr(exc, '_get_reason') else str(exc)}",
            ) from exc

    @app.post(
        "/events",
        response_model=CalendarEvent,
        status_code=status.HTTP_201_CREATED,
        tags=["Events"],
    )
    def create_event(
        payload: EventCreateRequest,
        user: UserIdentity = Depends(get_current_user),
        service: CalendarService = Depends(service_provider),
    ):
        try:
            return service.create_event(user=user, req=payload)
        except EventConflictError as exc:
            return JSONResponse(
                status_code=status.HTTP_409_CONFLICT,
                content=exc.detail.model_dump(),
            )
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
        except HttpError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Google Calendar API error: {exc._get_reason() if hasattr(exc, '_get_reason') else str(exc)}",
            ) from exc

    @app.patch("/events/{event_id}", response_model=CalendarEvent, tags=["Events"])
    def update_event(
        event_id: str,
        payload: EventUpdateRequest,
        user: UserIdentity = Depends(get_current_user),
        service: CalendarService = Depends(service_provider),
    ):
        try:
            return service.update_event(user=user, event_id=event_id, req=payload)
        except EventConflictError as exc:
            return JSONResponse(
                status_code=status.HTTP_409_CONFLICT,
                content=exc.detail.model_dump(),
            )
        except EventPermissionError as exc:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
        except EventNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
        except HttpError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Google Calendar API error: {exc._get_reason() if hasattr(exc, '_get_reason') else str(exc)}",
            ) from exc

    @app.delete("/events/{event_id}", response_model=DeleteEventResponse, tags=["Events"])
    def delete_event(
        event_id: str,
        user: UserIdentity = Depends(get_current_user),
        service: CalendarService = Depends(service_provider),
    ) -> DeleteEventResponse:
        try:
            return service.delete_event(user=user, event_id=event_id)
        except EventPermissionError as exc:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
        except EventNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc
        except HttpError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Google Calendar API error: {exc._get_reason() if hasattr(exc, '_get_reason') else str(exc)}",
            ) from exc

    @app.get("/conflicts", response_model=list[ConflictLogEntry], tags=["Audit"])
    def list_conflict_logs(
        limit: int = Query(default=25, ge=1, le=100),
        _user: UserIdentity = Depends(get_current_user),
        service: CalendarService = Depends(service_provider),
    ) -> list[ConflictLogEntry]:
        return service.list_conflict_logs(limit=limit)

    @app.get(
        "/events/{event_id}/messages",
        response_model=list[OverlapMessage],
        tags=["Overlap Discussion"],
    )
    def list_overlap_messages(
        event_id: str,
        related_ids: Optional[str] = Query(
            default=None,
            description="Comma-separated IDs of overlapping sibling events",
        ),
        _user: UserIdentity = Depends(get_current_user),
        service: CalendarService = Depends(service_provider),
    ) -> list[OverlapMessage]:
        siblings = [s.strip() for s in (related_ids or "").split(",") if s.strip()]
        return service.list_overlap_messages(event_id, siblings)

    @app.post(
        "/events/{event_id}/messages",
        response_model=OverlapMessage,
        status_code=status.HTTP_201_CREATED,
        tags=["Overlap Discussion"],
    )
    def post_overlap_message(
        event_id: str,
        payload: OverlapMessageCreate,
        user: UserIdentity = Depends(get_current_user),
        service: CalendarService = Depends(service_provider),
    ) -> OverlapMessage:
        return service.post_overlap_message(user=user, event_id=event_id, req=payload)

    @app.delete(
        "/events/{event_id}/messages/{message_id}",
        status_code=status.HTTP_204_NO_CONTENT,
        tags=["Overlap Discussion"],
    )
    def delete_overlap_message(
        event_id: str,
        message_id: str,
        user: UserIdentity = Depends(get_current_user),
        service: CalendarService = Depends(service_provider),
    ) -> None:
        _ = event_id
        try:
            service.delete_overlap_message(user=user, message_id=message_id)
        except EventPermissionError as exc:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
        except EventNotFoundError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    return app


app = create_app()
