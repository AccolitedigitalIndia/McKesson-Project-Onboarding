"""Request dependencies and helpers for the server-side session login."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated

import httpx
from fastapi import Depends, HTTPException, Request
from jwt.exceptions import InvalidTokenError, PyJWKClientError
from mckesson_logging import AccessDenied

from auth_core.log import get_logger
from auth_core.oidc import AuthContext, auth_context_from_claims, verify_oidc_token
from auth_core.session_login.backend import SessionBackend
from auth_core.session_login.oidc_client import TokenError, refresh_tokens
from auth_core.session_login.sessions import Session, SessionStore, now
from auth_core.session_login.settings import Settings

logger = get_logger(__name__)

_UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


@dataclass
class SessionLoginState:
    """What `install_session_login` keeps on `app.state.session_login`."""

    settings: Settings | None
    store: SessionStore
    http_client_factory: Callable[[], httpx.AsyncClient]
    default_cookie_name: str = "session"
    # True: refuse to boot outside dev if login is not configured. False: no Okta
    # variables at all just means cookie login is off (e.g. a Bearer-only deploy).
    required: bool = True
    # Where sessions live. Set by install_session_login (the in-memory backend by default).
    backend: SessionBackend | None = None


def get_state(request: Request) -> SessionLoginState:
    state: SessionLoginState | None = getattr(request.app.state, "session_login", None)
    if state is None:
        raise HTTPException(status_code=503, detail="Authentication is not configured")
    return state


def get_settings(request: Request) -> Settings:
    settings = get_state(request).settings
    if settings is None:
        raise HTTPException(status_code=503, detail="Authentication is not configured")
    return settings


def get_store(request: Request) -> SessionStore:
    return get_state(request).store


def get_client_factory(request: Request) -> Callable[[], httpx.AsyncClient]:
    return get_state(request).http_client_factory


SettingsDep = Annotated[Settings, Depends(get_settings)]
StoreDep = Annotated[SessionStore, Depends(get_store)]
ClientFactoryDep = Annotated[Callable[[], httpx.AsyncClient], Depends(get_client_factory)]


def require_same_origin(request: Request, settings: SettingsDep) -> None:
    """CSRF guard for state-changing requests (on top of the SameSite=Lax cookie).

    Browsers always send Origin on cross-site POSTs, so a request without a
    matching Origin is refused.
    """
    if request.method in _UNSAFE_METHODS and request.headers.get("origin") != settings.web_origin:
        raise AccessDenied("Origin not allowed", reason="origin_not_allowed")


def _unauthorized() -> HTTPException:
    return HTTPException(status_code=401, detail="Not authenticated")


async def resolve_session(
    request: Request,
    settings: Settings,
    store: SessionStore,
    client_factory: Callable[[], httpx.AsyncClient],
) -> Session:
    """Look up the session behind the request's cookie (see `resolve_session_by_id`)."""
    return await resolve_session_by_id(
        request.cookies.get(settings.cookie_name), settings, store, client_factory
    )


async def resolve_session_by_id(
    session_id: str | None,
    settings: Settings,
    store: SessionStore,
    client_factory: Callable[[], httpx.AsyncClient],
) -> Session:
    """Look up the session for a cookie value, enforce timeouts, refresh when due.

    Raises 401 if there is no valid session.
    """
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
                tokens = await refresh_tokens(
                    client,
                    settings,
                    refresh_token=session.refresh_token,
                    dpop_key=session.dpop_key,
                )
        except TokenError as e:
            logger.warning("session_refresh_failed", error=str(e))
            store.delete(session_id)
            raise _unauthorized() from e
        # Groups (and so staff roles) were copied in at login. Re-read them from
        # the refreshed ID token so a role removed in Okta stops working within
        # one access-token lifetime, not at the end of the session. If the
        # refresh brings no verifiable ID token for the same user, end the
        # session rather than keep trusting the old groups.
        if not tokens.id_token:
            logger.warning("session_refresh_failed", error="no_id_token")
            store.delete(session_id)
            raise _unauthorized()
        try:
            # PyJWKClient does blocking network I/O for the key set; keep it off the loop.
            claims = await asyncio.to_thread(
                verify_oidc_token,
                tokens.id_token,
                jwks_url=settings.jwks_url,
                issuer=settings.issuer,
                audience=settings.client_id,  # an ID token's audience is the client id
            )
        except (InvalidTokenError, PyJWKClientError, OSError, ValueError) as e:
            logger.warning("session_refresh_failed", error=f"id_token_rejected:{type(e).__name__}")
            store.delete(session_id)
            raise _unauthorized() from e
        refreshed = auth_context_from_claims(claims)
        if refreshed.user_id != session.sub:
            logger.warning("session_refresh_failed", error="id_token_subject_changed")
            store.delete(session_id)
            raise _unauthorized()
        groups_changed = set(refreshed.groups) != set(session.groups)
        session.groups = refreshed.groups
        session.org_id = refreshed.org_id

        rotated = tokens.refresh_token is not None and tokens.refresh_token != session.refresh_token
        session.access_token = tokens.access_token
        # Okta rotates refresh tokens: keep the new one, or the old if none was returned.
        session.refresh_token = tokens.refresh_token or session.refresh_token
        logger.info(
            "session_refreshed",
            sub=session.sub,
            expires_in=tokens.expires_in,
            refresh_token_rotated=rotated,
            groups_changed=groups_changed,
        )
        session.access_expires_at = t + tokens.expires_in

    session.last_seen_at = t
    return session


def peek_session(request: Request, settings: Settings, store: SessionStore) -> Session | None:
    """The live session behind the request's cookie (see `peek_session_by_id`)."""
    return peek_session_by_id(request.cookies.get(settings.cookie_name), settings, store)


def peek_session_by_id(
    session_id: str | None, settings: Settings, store: SessionStore
) -> Session | None:
    """The live session for a cookie value WITHOUT counting this as activity.

    Used by the timeout warning to read the remaining time: polling it must not
    keep an idle session alive. Expired sessions are dropped and return None.
    """
    session = store.get(session_id) if session_id else None
    if session is None:
        return None
    t = now()
    if (
        t - session.created_at > settings.session_absolute_seconds
        or t - session.last_seen_at > settings.session_idle_seconds
        # Same cutoff as resolve_session: without a refresh token the session
        # ends when the access token is due, so report it signed out (401)
        # rather than "0 seconds left".
        or (
            not session.refresh_token
            and session.access_expires_at - t < settings.refresh_skew_seconds
        )
    ):
        store.delete(session_id)  # type: ignore[arg-type]
        return None
    return session


def session_status(session: Session, settings: Settings) -> dict[str, int]:
    """Seconds until the idle and absolute timeouts, and when to warn."""
    t = now()
    idle = max(0, int(session.last_seen_at + settings.session_idle_seconds - t))
    absolute = max(0, int(session.created_at + settings.session_absolute_seconds - t))
    ends_in = min(idle, absolute)
    if not session.refresh_token:
        # Without a refresh token the session also ends when the access token
        # is due for refresh (resolve_session drops it then).
        ends_in = min(
            ends_in, max(0, int(session.access_expires_at - settings.refresh_skew_seconds - t))
        )
    return {
        "idleExpiresIn": idle,
        "absoluteExpiresIn": absolute,
        "expiresIn": ends_in,
        "warningSeconds": settings.session_warning_seconds,
    }


async def current_session(
    request: Request,
    settings: SettingsDep,
    store: StoreDep,
    client_factory: ClientFactoryDep,
) -> Session:
    return await resolve_session(request, settings, store, client_factory)


CurrentSession = Annotated[Session, Depends(current_session)]


async def optional_session(request: Request) -> Session | None:
    """The session for this request, or None if cookie login is off or no cookie is sent.

    Raises 401 only when a cookie is sent but its session is invalid or expired.
    Lets a BFF that also accepts Bearer tokens try the cookie first.
    """
    state: SessionLoginState | None = getattr(request.app.state, "session_login", None)
    if state is None or state.settings is None:
        return None
    if not request.cookies.get(state.settings.cookie_name):
        return None
    return await resolve_session(request, state.settings, state.store, state.http_client_factory)


def auth_context_from_session(session: Session) -> AuthContext:
    return AuthContext(
        user_id=session.sub,
        org_id=session.org_id,
        email=session.email,
        groups=list(session.groups),
        access_token=session.access_token,
        idp_user_id=session.idp_user_id,
        name=session.name,
    )


def get_backend(request: Request) -> SessionBackend:
    backend = get_state(request).backend
    if backend is None:
        raise HTTPException(status_code=503, detail="Authentication is not configured")
    return backend


BackendDep = Annotated[SessionBackend, Depends(get_backend)]


async def current_auth(request: Request) -> AuthContext:
    """The signed-in user for this request's cookie, through the session backend (401 if none)."""
    settings = get_settings(request)
    cookie = request.cookies.get(settings.cookie_name)
    if not cookie:
        raise _unauthorized()
    return await get_backend(request).authenticate(cookie)


CurrentAuth = Annotated[AuthContext, Depends(current_auth)]


async def optional_auth_context(request: Request) -> AuthContext | None:
    """Like `optional_session`, but through the backend and returning the signed-in user.

    None if cookie login is off or no cookie is sent. Raises (401, 403 or 503) when a cookie is
    sent and the backend refuses it: a 503 must reach the caller, never turn into "no session".
    """
    state: SessionLoginState | None = getattr(request.app.state, "session_login", None)
    if state is None or state.settings is None or state.backend is None:
        return None
    cookie = request.cookies.get(state.settings.cookie_name)
    if not cookie:
        return None
    return await state.backend.authenticate(cookie)
