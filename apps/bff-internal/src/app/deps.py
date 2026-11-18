"""Request dependencies: settings, store, HTTP client, session and CSRF checks."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated

import httpx
from app.config import Settings
from app.logging import get_logger
from app.oidc import TokenError, refresh_tokens
from app.sessions import Session, SessionStore, now
from fastapi import Depends, HTTPException, Request

logger = get_logger(__name__)

_UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def get_settings(request: Request) -> Settings:
    settings: Settings | None = request.app.state.settings
    if settings is None:
        raise HTTPException(status_code=503, detail="Authentication is not configured")
    return settings


def get_store(request: Request) -> SessionStore:
    store: SessionStore = request.app.state.store
    return store


def get_client_factory(request: Request) -> Callable[[], httpx.AsyncClient]:
    factory: Callable[[], httpx.AsyncClient] = request.app.state.http_client_factory
    return factory


SettingsDep = Annotated[Settings, Depends(get_settings)]
StoreDep = Annotated[SessionStore, Depends(get_store)]
ClientFactoryDep = Annotated[Callable[[], httpx.AsyncClient], Depends(get_client_factory)]


def require_same_origin(request: Request, settings: SettingsDep) -> None:
    """CSRF guard for state-changing requests (on top of the SameSite=Lax cookie).

    Browsers always send Origin on cross-site POSTs, so a request without a
    matching Origin is refused.
    """
    if request.method in _UNSAFE_METHODS and request.headers.get("origin") != settings.web_origin:
        raise HTTPException(status_code=403, detail="Origin not allowed")


def _unauthorized() -> HTTPException:
    return HTTPException(status_code=401, detail="Not authenticated")


async def current_session(
    request: Request,
    settings: SettingsDep,
    store: StoreDep,
    client_factory: ClientFactoryDep,
) -> Session:
    session_id = request.cookies.get(settings.cookie_name)
    if not session_id:
        raise _unauthorized()
    session = store.get(session_id)
    if session is None:
        raise _unauthorized()

    t = now()
    if (
        t - session.created_at > settings.session_absolute_seconds
        or t - session.last_seen_at > settings.session_idle_seconds
    ):
        store.delete(session_id)
        raise _unauthorized()

    if session.access_expires_at - t < settings.refresh_skew_seconds:
        if not session.refresh_token:
            store.delete(session_id)
            raise _unauthorized()
        try:
            async with client_factory() as client:
                tokens = await refresh_tokens(client, settings, refresh_token=session.refresh_token)
        except TokenError as e:
            logger.warning("session_refresh_failed", error=str(e))
            store.delete(session_id)
            raise _unauthorized() from e
        rotated = tokens.refresh_token is not None and tokens.refresh_token != session.refresh_token
        session.access_token = tokens.access_token
        # Okta rotates refresh tokens: keep the new one, or the old if none was returned.
        session.refresh_token = tokens.refresh_token or session.refresh_token
        logger.info(
            "session_refreshed",
            sub=session.sub,
            expires_in=tokens.expires_in,
            refresh_token_rotated=rotated,
        )
        session.access_expires_at = t + tokens.expires_in

    session.last_seen_at = t
    return session


CurrentSession = Annotated[Session, Depends(current_session)]
