"""The cookie resolver for ``authz_core.Interceptor``: who is calling a BFF.

``SessionCookieResolver`` reads the BFF's session cookie, has the session backend authenticate it
(``SessionCoreBackend.authenticate``: 401 / 403 / 503) and turns the signed-in user into an
``authz_core.Caller``. The interceptor then decides what that user may do. The backend call is
bounded by ``lookup_timeout`` (the interceptor does not time the resolver): a hung store is 503.
Every refusal writes one ``access_denied`` line with a reason.

A BFF that also takes a Bearer token (the customer BFF: Swagger, API clients, the Supabase
bridge) passes ``allow_bearer=True`` and its own Bearer check. The precedence is the customer
BFF's (``resolve_auth_context``): the cookie wins; a cookie whose session is gone (401) falls back
to the Bearer token when one is sent; any other refusal of the cookie (403, 503) reaches the caller
and is never turned into a second try. Without a cookie the Bearer token is used.

A BFF has no trusted-service credential: a ``@trusted_service`` route is refused (403). Logs carry
no cookie, token or email.
"""

from __future__ import annotations

import asyncio
import inspect
import time
from collections.abc import Awaitable, Callable
from typing import Protocol

from auth_core.oidc import AuthContext, is_internal
from authz_core.types import Caller
from fastapi import HTTPException, Request
from mckesson_db.constants import UserType
from mckesson_logging import get_logger

log = get_logger(__name__)

DEFAULT_LOOKUP_TIMEOUT_SECONDS = 3.0

BearerCheck = Callable[[Request], AuthContext | Awaitable[AuthContext]]


class CookieBackend(Protocol):
    """The part of a session backend the resolver uses (``SessionCoreBackend`` has it)."""

    async def authenticate(self, cookie: str) -> AuthContext: ...


def _unauthorized() -> HTTPException:
    return HTTPException(status_code=401, detail="Not authenticated")


def _forbidden() -> HTTPException:
    return HTTPException(status_code=403, detail="Forbidden")


def _unavailable() -> HTTPException:
    return HTTPException(status_code=503, detail="Service unavailable")


# The access_denied reason for a backend refusal of the cookie, by status.
_COOKIE_REASONS = {401: "session_invalid", 403: "session_refused", 503: "store_unavailable"}


def _deny(reason: str, path: str, method: str, status: int = 403) -> None:
    """The one line of a refusal (the interceptor does not log resolver ones): ``access_denied``
    for a 403 (authenticated, not allowed), ``auth_refused`` for a 401 or a 5xx (no usable
    identity, or the store or the token check is down). Any 5xx is an outage, not a refused
    caller: it is logged at error with outcome failure. Ids only: never the cookie, a token or an
    email."""
    event = "access_denied" if status == 403 else "auth_refused"
    # The caller's address is on this line through the request context (`client_ip`). A 401 has no
    # user to link it to; a 403 is a signed-in user, whose id the context adds once resolved.
    # TODO(CM): also send this refusal to CM once that process is defined; the log line stays.
    # A 5xx means the store or the bearer check failed: processing cannot go on, so it is an
    # error, not a denial.
    if status >= 500:
        log.error(
            event, category="security", outcome="failure", reason=reason, route=path, method=method
        )
        return
    log.info(event, category="security", outcome="denied", reason=reason, route=path, method=method)


def _route(request: Request) -> str:
    return getattr(request.scope.get("route"), "path_format", None) or "unmatched"


def _has_bearer(request: Request) -> bool:
    # The same test as the customer BFF's resolve_auth_context.
    return request.headers.get("Authorization", "").startswith("Bearer ")


def caller_from_context(context: AuthContext) -> Caller:
    """The ``Caller`` for a signed-in user. Holds ids only: no email, name, group or token."""
    return Caller(
        user_uid=context.user_uid,
        user_type=(UserType.INTERNAL if is_internal(context) else UserType.EXTERNAL).value,
        tenant_uids=frozenset(),
        # The session row, for a database-backed session (None for a Bearer token).
        session_uid=context.session_uid,
        # The Okta uid only: a Bearer token's `sub` can be the login email.
        idp_user_id=context.idp_user_id or None,
        trusted_service=False,
    )


class SessionCookieResolver:
    """A ``authz_core.sources.CallerResolver`` for a BFF that signs users in with a cookie."""

    def __init__(
        self,
        cookie_name: str,
        backend: CookieBackend,
        *,
        allow_bearer: bool = False,
        bearer: BearerCheck | None = None,
        lookup_timeout: float = DEFAULT_LOOKUP_TIMEOUT_SECONDS,
    ) -> None:
        if not cookie_name:
            raise ValueError("cookie_name must not be empty")
        if allow_bearer != (bearer is not None):
            # Either half alone is a wiring mistake: refuse it rather than guess.
            raise ValueError("allow_bearer=True needs a bearer check, and a bearer check needs it")
        if lookup_timeout <= 0:
            raise ValueError("lookup_timeout must be above zero")
        self._cookie_name = cookie_name
        self._backend = backend
        self._bearer = bearer
        self._lookup_timeout = lookup_timeout

    async def resolve(self, request: Request, *, trusted_only: bool) -> Caller:
        path, method = _route(request), request.method
        if trusted_only:
            # A BFF holds no service credential: a cookie or a user's token never opens one.
            log.error(
                "access_denied",
                category="security",
                outcome="failure",
                reason="trusted_service_unconfigured",
                route=path,
                method=method,
            )
            raise _forbidden()

        cookie = request.cookies.get(self._cookie_name)
        if cookie:
            started = time.monotonic()
            try:
                # The backend bounds nothing itself: a hung store must be a 503, not a hang.
                async with asyncio.timeout(self._lookup_timeout):
                    context = await self._backend.authenticate(cookie)
            except TimeoutError as exc:
                log.error(
                    "session_lookup_failed",
                    reason="lookup_timeout",
                    error=type(exc).__name__,
                    duration_ms=round((time.monotonic() - started) * 1000, 2),
                    route=path,
                    method=method,
                )
                raise _unavailable() from exc
            except HTTPException as e:
                # Only "this cookie is not a live session" may fall back to Bearer. A 403 or a
                # 503 reaches the caller, never a second try.
                if e.status_code != 401 or self._bearer is None or not _has_bearer(request):
                    _deny(
                        _COOKIE_REASONS.get(e.status_code, "session_refused"),
                        path,
                        method,
                        e.status_code,
                    )
                    raise
            else:
                return caller_from_context(context)

        if self._bearer is not None and _has_bearer(request):
            try:
                result = self._bearer(request)
                context = await result if inspect.isawaitable(result) else result
            except HTTPException as e:
                _deny("bearer_refused", path, method, e.status_code)
                raise
            return caller_from_context(context)

        _deny("no_credentials", path, method, 401)
        raise _unauthorized()


__all__ = ["BearerCheck", "CookieBackend", "SessionCookieResolver", "caller_from_context"]
