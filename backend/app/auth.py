from __future__ import annotations

import hmac
import time
from typing import Optional

import httpx
from fastapi import Header, HTTPException, status

from app.config import Settings, get_settings
from app.models import UserIdentity

GOOGLE_USERINFO_URL = "https://www.googleapis.com/oauth2/v3/userinfo"

# Short-lived in-memory cache of Google access_token -> (expires_monotonic, UserIdentity)
_GOOGLE_USERINFO_CACHE: dict[str, tuple[float, UserIdentity]] = {}
_CACHE_TTL_SECONDS = 300.0


def resolve_mcp_api_key(token: str, settings: Settings) -> Optional[UserIdentity]:
    """Check if `token` matches an environment-configured user-scoped MCP API key."""
    if not token:
        return None
    for configured_key, meta in settings.mcp_api_keys.items():
        if hmac.compare_digest(token, configured_key):
            return UserIdentity(
                email=meta["email"],
                name=meta["name"],
                auth_source="mcp_api_key",
            )
    return None


async def verify_google_access_token(access_token: str) -> UserIdentity:
    """Validate a Google OAuth 2.0 access token via Google's userinfo endpoint."""
    now = time.monotonic()
    cached = _GOOGLE_USERINFO_CACHE.get(access_token)
    if cached and cached[0] > now:
        return cached[1]

    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            resp = await client.get(
                GOOGLE_USERINFO_URL,
                headers={"Authorization": f"Bearer {access_token}"},
            )
    except (httpx.TimeoutException, httpx.RequestError) as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Temporarily unable to reach Google authentication service. Please retry.",
        ) from exc

    if resp.status_code >= 500:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google authentication service is temporarily unavailable. Please retry.",
        )

    if resp.status_code != 200:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token. Please sign in again.",
        )

    payload = resp.json()
    email = str(payload.get("email", "")).strip().lower()
    if not email:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Google token did not include a verified email address.",
        )

    settings = get_settings()
    raw_name = str(payload.get("name") or email.split("@")[0]).strip()
    display_name = settings.resolve_display_name(email, raw_name)

    identity = UserIdentity(
        email=email,
        name=display_name,
        picture=payload.get("picture"),
        auth_source="google_oauth",
        google_access_token=access_token,
    )

    # Bound cache size to avoid unbounded growth
    if len(_GOOGLE_USERINFO_CACHE) > 200:
        _GOOGLE_USERINFO_CACHE.clear()
    _GOOGLE_USERINFO_CACHE[access_token] = (now + _CACHE_TTL_SECONDS, identity)
    return identity


async def authenticate_bearer_token(token: str, settings: Settings) -> UserIdentity:
    """Authenticate either a user-scoped MCP API key or a Google OAuth access token."""
    cleaned = token.strip()
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing bearer token.",
        )

    mcp_user = resolve_mcp_api_key(cleaned, settings)
    if mcp_user is not None:
        return mcp_user

    return await verify_google_access_token(cleaned)


async def get_current_user(
    authorization: Optional[str] = Header(default=None),
) -> UserIdentity:
    """FastAPI dependency that extracts and verifies the Bearer token."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authorization header with Bearer token is required.",
        )
    token = authorization[7:].strip()
    return await authenticate_bearer_token(token, get_settings())


def verify_internal_secret(
    x_internal_secret: Optional[str] = Header(default=None),
) -> None:
    """Verify server-to-server requests from NextAuth frontend."""
    settings = get_settings()
    if not settings.backend_internal_secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="BACKEND_INTERNAL_SECRET is not configured on the backend.",
        )
    if not x_internal_secret or not hmac.compare_digest(
        x_internal_secret.strip(),
        settings.backend_internal_secret.strip(),
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid internal secret.",
        )
