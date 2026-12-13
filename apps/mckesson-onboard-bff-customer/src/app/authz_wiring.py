"""The shared interceptor (authz-core) for this BFF: who is calling, and what they may do (MPL-351).

``build_interceptor()`` returns the one ``authz_core.Interceptor`` of the app. Every route declares
``@public``, ``@authenticated``, ``@requires`` or ``@requires_any`` (from ``authz_core``); the
permission codes are read from the database on every call, in every environment and session mode.

**Who is calling** (``CustomerCallerResolver``) is ``session_login``'s ``SessionCookieResolver``
with this BFF's precedence: the session cookie first, then ``Authorization: Bearer`` (Swagger,
API clients, the Supabase bridge). On top of it, for each request:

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

Logging follows ADR-0005 (the row lookup logs in ``session_login.identity_rows``): ids and a
reason, never the email, a token or a cookie.
"""

from __future__ import annotations

import uuid
from typing import Any

from app.auth import AUTH_CONTEXT_STATE, get_auth_context
from app.db.engine import get_sessionmaker
from app.mock import users as mock_users
from auth_core.oidc import AuthContext
from auth_core.session_login import require_same_origin
from authz_core import Caller, Interceptor
from fastapi import HTTPException, Request
from mckesson_logging import AccessDenied, bind_user_context
from session_login import identity_rows
from session_login.resolvers import SessionCookieResolver
from session_login.wiring import AppPermissionSource as _AppPermissionSource
from session_login.wiring import CookieSeen, route_of, session_state

LOOKUP_TIMEOUT_SECONDS = 3.0
# The cookie name when cookie login is off (no settings loaded): no cookie is a session then.
_FALLBACK_COOKIE_NAME = "bff_customer_session"


async def user_uids_by_email(email: str, user_type: str, idp_user_id: str = "") -> list[uuid.UUID]:
    """The active ``onboard.user`` rows of this type with this email (at most two are read), on
    this app's engine. Reads only; a database error (or no database configured) propagates and is
    answered 503. The rules are shared with the staff BFF (``session_login.identity_rows``).

    Local mock sign-in (``app.mock.users``): a mock customer is answered from memory, no row."""
    mock = mock_users.by_email(email) if user_type == mock_users.EXTERNAL else None
    if mock is not None:
        return [mock.uid]
    return await identity_rows.user_uids_by_email(get_sessionmaker(), email, user_type, idp_user_id)


class AppPermissionSource(_AppPermissionSource):
    """The shared ``session_login.wiring.AppPermissionSource`` on this app's engine, taken at each
    call: the engine is created on first use (``DATABASE_URL`` is read then) and replaced after
    ``dispose_engine``. With no database configured the lookup fails, and the interceptor answers
    503. A local mock user's codes come from memory (``app.mock.users``)."""

    def __init__(self) -> None:
        super().__init__(get_sessionmaker)

    async def codes_for(self, caller: Caller) -> frozenset[str] | None:
        mock = mock_users.by_uid(caller.user_uid)
        if mock is not None:
            return mock_users.permission_codes(mock)
        return await super().codes_for(caller)


class _Seen(CookieSeen):
    """The shared cookie recording, plus the Bearer check's answer: the resolver's answer can be
    handed to the handler without a second lookup."""

    def __init__(self, backend: Any) -> None:
        super().__init__(backend)
        self.bearer_context: AuthContext | None = None

    def bearer(self, request: Request) -> AuthContext:
        # get_auth_context verifies the token and binds the log context.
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
        settings, backend, cookie_name = session_state(request, _FALLBACK_COOKIE_NAME)
        seen = _Seen(backend)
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
        """The caller with its ``onboard.user`` row, matched by the verified email and type
        (the shared rules: ``session_login.identity_rows.caller_with_user_row``)."""
        path, method = route_of(request)

        async def lookup(email: str, user_type: str, idp_user_id: str) -> list[uuid.UUID]:
            # Looked up on the module at call time: this is the app's one lookup seam.
            return await user_uids_by_email(email, user_type, idp_user_id)

        return await identity_rows.caller_with_user_row(
            caller,
            email=context.email,
            lookup=lookup,
            route=path,
            method=method,
            timeout=self._lookup_timeout,
        )


def build_interceptor() -> Interceptor:
    """The app's interceptor. Register it before any route is added (a router copies the app's
    dependencies when a route is added), then call ``authz_core.assert_routes_declared``."""
    return Interceptor(CustomerCallerResolver(), AppPermissionSource())
