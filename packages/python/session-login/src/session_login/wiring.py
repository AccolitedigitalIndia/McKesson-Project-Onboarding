"""The parts of a BFF's interceptor wiring that both BFFs share (customer and staff).

* ``AppPermissionSource``: ``authz_core.DbPermissionSource`` on the BFF's own engine, taken at each
  call (the engine is created on first use and replaced after a dispose);
* ``route_of`` / ``elapsed_ms``: the route template and a duration for log lines;
* ``session_state``: the session-login settings, backend and cookie name of this request's app;
* ``CookieSeen``: the session backend as the resolver sees it, recording what it returned so the
  handler can reuse it (one ``authenticate`` per request, never two);
* ``run_lookup``: a read under a timeout; any failure is a 503 and one ``access_denied`` line
  (fail closed, the error logged by type only: a database message can carry SQL parameters).
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from auth_core.oidc import AuthContext
from authz_core import Caller, DbPermissionSource
from fastapi import HTTPException, Request
from onboard_logging import get_logger
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

log = get_logger(__name__)

T = TypeVar("T")


class AppPermissionSource:
    """``authz_core.DbPermissionSource`` on the app's engine, taken at each call. With no database
    configured the lookup fails, and the interceptor answers 503."""

    def __init__(self, get_sessionmaker: Callable[[], async_sessionmaker[AsyncSession]]) -> None:
        self._get_sessionmaker = get_sessionmaker

    async def codes_for(self, caller: Caller) -> frozenset[str] | None:
        return await DbPermissionSource(self._get_sessionmaker()).codes_for(caller)


def route_of(request: Request) -> tuple[str, str]:
    path = getattr(request.scope.get("route"), "path_format", None) or "unmatched"
    return path, request.method


def elapsed_ms(started: float) -> float:
    return round((time.monotonic() - started) * 1000, 2)


def session_state(request: Request, fallback_cookie_name: str) -> tuple[Any, Any, str]:
    """(settings, backend, cookie name) of the app's cookie login. Without settings cookie login
    is off: the backend is None (a cookie names no session) and the cookie name is the app's
    default."""
    state = getattr(request.app.state, "session_login", None)
    settings = getattr(state, "settings", None)
    backend = state.backend if state is not None and settings is not None else None
    cookie_name = (
        settings.cookie_name
        if settings is not None
        else getattr(state, "default_cookie_name", None) or fallback_cookie_name
    )
    return settings, backend, cookie_name


class CookieSeen:
    """For one request: the app's session backend, recording what it returned."""

    def __init__(self, backend: Any) -> None:
        self._backend = backend
        self.cookie_context: AuthContext | None = None

    async def authenticate(self, cookie: str) -> AuthContext:
        if self._backend is None:
            # Cookie login is off (no settings): a cookie names no session.
            raise HTTPException(status_code=401, detail="Not authenticated")
        context: AuthContext = await self._backend.authenticate(cookie)
        self.cookie_context = context
        return context


async def run_lookup(
    read: Callable[[], Awaitable[T]],
    *,
    timeout: float,
    error_event: str,
    reason: str,
    route: str,
    method: str,
) -> T:
    """`await read()` under `timeout`. Any failure (a timeout included) logs `error_event` (error
    type, duration) and one `access_denied` line with `reason`, and is a 503, never an allow."""
    started = time.monotonic()
    try:
        async with asyncio.timeout(timeout):
            return await read()
    except Exception as exc:  # fail closed on anything
        log.error(
            error_event,
            error=type(exc).__name__,
            duration_ms=elapsed_ms(started),
            route=route,
            method=method,
        )
        log.warning("access_denied", reason=reason, route=route, method=method)
        raise HTTPException(status_code=503, detail="Service unavailable") from exc
