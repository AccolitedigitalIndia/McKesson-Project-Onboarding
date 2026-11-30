"""The shared interceptor (authz-core) for this BFF: who is calling, and what they may do (MPL-351).

``build_interceptor()`` returns the one ``authz_core.Interceptor`` of the app. Every route declares
``@public``, ``@authenticated``, ``@requires`` or ``@requires_any`` (from ``authz_core``); the
permission codes are read from the database on every call, in every environment and session mode.

**Who is calling** (``CustomerCallerResolver``) is ``session_login``'s ``SessionCookieResolver``
with this BFF's precedence: the session cookie first, then ``Authorization: Bearer`` (mock mode,
tests, Swagger, the Supabase bridge). On top of it, for each request:

* the ``AuthContext`` the session backend (or the Bearer check) returned is kept on
  ``request.state`` (``AUTH_CONTEXT_STATE``), so the handler's ``CurrentUser`` reuses it: one
  ``backend.authenticate`` per request, never two;
* a cookie caller is bound to the log context (``idp_user_id``, ``customer_id``) and, for a
  state-changing method, must pass the same-origin (CSRF) check, exactly as before;
* a caller the session does not name a user row for (the in-memory login, a Bearer token, mock
  mode) is matched to its existing ``onboard.user`` row by the verified email and the user type
  (staff or customer). No single active row is a 403 (``no_user_row``), never an allow; a row is
  never created here.

``Caller.tenant_uids`` is always empty on this BFF: handlers must not read it. Which customer a
caller belongs to is decided by ``app.access`` (``require_customer_access``), not by the Caller.

Logging follows ADR-0005: ids and a reason, never the email, a token or a cookie.
"""

from __future__ import annotations

import asyncio
import dataclasses
import time
import uuid
from collections.abc import Sequence
from typing import Any

from app.auth import AUTH_CONTEXT_STATE, get_auth_context
from app.db.engine import get_sessionmaker
from app.logging import get_logger
from auth_core.oidc import AuthContext
from auth_core.session_login import require_same_origin
from authz_core import Caller, DbPermissionSource, Interceptor
from fastapi import HTTPException, Request
from onboard_logging import AccessDenied, bind_user_context
from session_login.resolvers import SessionCookieResolver
from sqlalchemy import text

log = get_logger(__name__)

LOOKUP_TIMEOUT_SECONDS = 3.0
# The cookie name when cookie login is off (no settings loaded): no cookie is a session then.
_FALLBACK_COOKIE_NAME = "bff_customer_session"

# The caller's own row: an active user of the caller's type with this email. Email is unique among
# staff but not across the two types, and a customer address may (in principle) appear twice: only
# exactly one row is a match, never a guess.
_USER_BY_EMAIL = text(
    """
    SELECT u.uid
      FROM onboard."user" u
     WHERE lower(u.email) = lower(:email)
       AND u.user_type = :user_type
       AND u.status = 'active'
     LIMIT 2
    """
)


async def user_uids_by_email(email: str, user_type: str) -> list[uuid.UUID]:
    """The active ``onboard.user`` rows of this type with this email (at most two are read).

    Reads only; a database error (or no database configured) propagates and is answered 503."""
    async with get_sessionmaker()() as db:
        rows = await db.execute(_USER_BY_EMAIL, {"email": email, "user_type": user_type})
        found: Sequence[Any] = rows.scalars().all()
    return [uuid.UUID(str(uid)) for uid in found]


class AppPermissionSource:
    """``authz_core.DbPermissionSource`` on the app's engine, taken at each call: the engine is
    created on first use (``DATABASE_URL`` is read then) and replaced after ``dispose_engine``.
    With no database configured the lookup fails, and the interceptor answers 503."""

    async def codes_for(self, caller: Caller) -> frozenset[str] | None:
        return await DbPermissionSource(get_sessionmaker()).codes_for(caller)


def _ms(started: float) -> float:
    return round((time.monotonic() - started) * 1000, 2)


def _route(request: Request) -> tuple[str, str]:
    path = getattr(request.scope.get("route"), "path_format", None) or "unmatched"
    return path, request.method


class _Seen:
    """For one request: the app's session backend, recording what it (or the Bearer check)
    returned, so the resolver's answer can be handed to the handler without a second lookup."""

    def __init__(self, backend: Any) -> None:
        self._backend = backend
        self.cookie_context: AuthContext | None = None
        self.bearer_context: AuthContext | None = None

    async def authenticate(self, cookie: str) -> AuthContext:
        if self._backend is None:
            # Cookie login is off (no settings): a cookie names no session. A Bearer token sent
            # with it is still tried, as before.
            raise HTTPException(status_code=401, detail="Not authenticated")
        context: AuthContext = await self._backend.authenticate(cookie)
        self.cookie_context = context
        return context

    def bearer(self, request: Request) -> AuthContext:
        # get_auth_context verifies the token (mock mode: decodes it) and binds the log context.
        context = get_auth_context(request)
        self.bearer_context = context
        return context


class CustomerCallerResolver:
    """The ``authz_core.CallerResolver`` of this BFF (see the module docstring)."""

    def __init__(self, *, lookup_timeout: float = LOOKUP_TIMEOUT_SECONDS) -> None:
        if lookup_timeout <= 0:
            raise ValueError("lookup_timeout must be above zero")
        self._lookup_timeout = lookup_timeout

    async def resolve(self, request: Request, *, trusted_only: bool) -> Caller:
        state = getattr(request.app.state, "session_login", None)
        settings = getattr(state, "settings", None)
        seen = _Seen(state.backend if state is not None and settings is not None else None)
        cookie_name = (
            settings.cookie_name
            if settings is not None
            else getattr(state, "default_cookie_name", None) or _FALLBACK_COOKIE_NAME
        )
        resolver = SessionCookieResolver(
            cookie_name,
            seen,
            allow_bearer=True,
            bearer=seen.bearer,
            lookup_timeout=self._lookup_timeout,
        )
        try:
            caller = await resolver.resolve(request, trusted_only=trusted_only)
        except HTTPException as e:
            if e.status_code == 403 and not isinstance(e, AccessDenied):
                # The resolver has written this refusal's access_denied line: say so, so the
                # access-denied handler adds the envelope but not a second line.
                headers = dict(e.headers) if e.headers else None
                raise AccessDenied(str(e.detail), logged=True, headers=headers) from e
            raise

        context = seen.cookie_context
        if context is not None:
            if settings is None:  # never: a cookie is only authenticated when settings exist
                raise HTTPException(status_code=503, detail="Authentication is not configured")
            # Every log line of this request, a denial included, says who it was (the IdP user id,
            # never an email) and the customer asked for. Bound before the Origin check so a
            # refused request is attributed too. (The Bearer check binds its own.)
            bind_user_context(
                request.scope,
                idp_user_id=context.link_key,
                customer_id=request.path_params.get("customer_id"),
            )
            # Browsers send cookies on their own, so a state-changing request needs the Origin
            # check (a Bearer request is not exposed to CSRF). A refusal is a 403, logged once.
            require_same_origin(request, settings)
        else:
            context = seen.bearer_context
        if context is None:  # the resolver returned without either: never let that through
            raise HTTPException(status_code=401, detail="Not authenticated")
        setattr(request.state, AUTH_CONTEXT_STATE, context)  # the handler's CurrentUser reuses it

        if caller.user_uid is None:
            caller = await self._with_user_row(request, caller, context)
        return caller

    async def _with_user_row(
        self, request: Request, caller: Caller, context: AuthContext
    ) -> Caller:
        """The caller with its ``onboard.user`` row, matched by the verified email and type."""
        path, method = _route(request)
        email = (context.email or "").strip()
        uids: list[uuid.UUID] = []
        if email and caller.user_type:
            started = time.monotonic()
            try:
                async with asyncio.timeout(self._lookup_timeout):
                    uids = await user_uids_by_email(email, caller.user_type)
            except Exception as exc:  # fail closed on anything, a timeout included
                # Type only: the message of a database error can carry SQL parameters.
                log.error(
                    "user_lookup_failed",
                    error=type(exc).__name__,
                    duration_ms=_ms(started),
                    route=path,
                    method=method,
                )
                log.warning("access_denied", reason="user_lookup_failed", route=path, method=method)
                raise HTTPException(status_code=503, detail="Service unavailable") from exc
            log.debug(
                "user_row_lookup_completed", rows=len(uids), duration_ms=_ms(started), route=path
            )
        if len(uids) != 1:
            log.warning(
                "access_denied",
                reason="no_user_row" if not uids else "user_ambiguous",
                user_type=caller.user_type,
                idp_user_id=caller.idp_user_id,
                route=path,
                method=method,
            )
            raise AccessDenied(logged=True)
        return dataclasses.replace(caller, user_uid=uids[0])


def build_interceptor() -> Interceptor:
    """The app's interceptor. Register it before any route is added (a router copies the app's
    dependencies when a route is added), then call ``authz_core.assert_routes_declared``."""
    return Interceptor(CustomerCallerResolver(), AppPermissionSource())
