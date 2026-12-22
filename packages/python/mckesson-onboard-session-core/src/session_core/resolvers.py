"""The service-token resolver for ``authz_core.Interceptor``: who is calling a service.

``ServiceTokenResolver`` turns a request into an ``authz_core.Caller`` and nothing else: the
interceptor decides what the caller may do (and reads the permissions). For a user route it:

1. reads the ``Authorization: Bearer`` service token and verifies it (``ServiceTokenVerifier``:
   signature, issuer, audience, lifetime): 401 otherwise;
2. loads the session the token names, under its own timeout (the interceptor does not time the
   resolver), and applies ``session_problem`` (expired, idle, user no longer active): 401
   otherwise. The token's user must be the session's user;
3. for an external user, narrows the token's tenant list to the tenants the user belongs to **now**
   (active ones), so a removed or disabled tenant stops working at once. A tenant the token does
   not name is never added; with none left the call is refused (403), so a handler never gets an
   empty tenant set that could be read as "no tenant filter".

For a ``@trusted_service`` route (``trusted_only=True``) only the service's own check counts: it
raises to refuse, and the caller is a trusted service with no user. A user's token never opens
such a route, and the service credential never opens a user route. Without a check configured a
trusted route is refused (403).

Whatever else goes wrong (no database, a query error, a timeout) is 503, never an allow. The
resolver only reads; it never writes or ends a session. Logs carry ids and a reason, never a token.
"""

from __future__ import annotations

import asyncio
import inspect
import time
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime
from typing import Protocol

from authz_core.types import Caller
from fastapi import HTTPException, Request
from mckesson_db.constants import UserType
from mckesson_logging import get_logger
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from session_core.errors import InvalidServiceToken
from session_core.permissions import DbTenantDirectory
from session_core.policy import SessionPolicy
from session_core.sessions import DbSessionStore, SessionView, session_problem
from session_core.tokens import ServiceTokenVerifier

log = get_logger(__name__)

DEFAULT_LOOKUP_TIMEOUT_SECONDS = 3.0

# Refuses by raising, and must be a plain function: an ``async def`` is refused (its un-awaited
# coroutine would never raise, so it would read as an allow). It may return the name of the service
# whose credential was presented (a non-empty string): the caller then carries it, so a route can
# name the services that may call it. Any other return value means "a trusted service, unnamed".
TrustedCheck = Callable[[Request], object]


class SessionLookup(Protocol):
    """What the resolver reads. It never writes."""

    async def session(self, session_uid: uuid.UUID) -> SessionView | None: ...

    async def tenant_uids(self, user_uid: uuid.UUID) -> frozenset[uuid.UUID]: ...


SessionLookupProvider = Callable[[], AbstractAsyncContextManager[SessionLookup]]


class DbSessionLookup:
    """``onboard.user_session`` and the user's active tenants, on one ``AsyncSession``."""

    def __init__(self, db: AsyncSession) -> None:
        self._sessions = DbSessionStore(db)
        self._tenants = DbTenantDirectory(db)

    async def session(self, session_uid: uuid.UUID) -> SessionView | None:
        return await self._sessions.get(session_uid)

    async def tenant_uids(self, user_uid: uuid.UUID) -> frozenset[uuid.UUID]:
        return await self._tenants.tenant_uids(user_uid)


def db_session_lookup(factory: async_sessionmaker[AsyncSession]) -> SessionLookupProvider:
    """The production provider: a short read-only session per request."""

    @asynccontextmanager
    async def provide() -> AsyncIterator[SessionLookup]:
        async with factory() as db:  # reads only: closing the session releases it
            yield DbSessionLookup(db)

    return provide


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=401, detail="Unauthorized", headers={"WWW-Authenticate": "Bearer"}
    )


def _forbidden() -> HTTPException:
    return HTTPException(status_code=403, detail="Forbidden")


def _unavailable() -> HTTPException:
    return HTTPException(status_code=503, detail="Service unavailable")


def _bearer(request: Request) -> str | None:
    scheme, _, value = request.headers.get("authorization", "").partition(" ")
    token = value.strip()
    return token if scheme.lower() == "bearer" and token else None


def _ms(started: float) -> float:
    return round((time.monotonic() - started) * 1000, 2)


def _route(request: Request) -> str:
    return getattr(request.scope.get("route"), "path_format", None) or "unmatched"


class _AsyncTrustedCheckError(Exception):
    """The configured trusted check is a coroutine function (a configuration mistake)."""


TRUSTED_CALLER = Caller(
    user_uid=None,
    user_type=None,
    tenant_uids=frozenset(),
    session_uid=None,
    idp_user_id=None,
    trusted_service=True,
)


class ServiceTokenResolver:
    """A ``authz_core.sources.CallerResolver`` for a service called with a session-core token."""

    def __init__(
        self,
        verifier: ServiceTokenVerifier,
        lookup: SessionLookupProvider,
        policy: SessionPolicy,
        *,
        clock: Callable[[], datetime] | None = None,
        lookup_timeout: float = DEFAULT_LOOKUP_TIMEOUT_SECONDS,
        trusted_check: TrustedCheck | None = None,
    ) -> None:
        if lookup_timeout <= 0:
            raise ValueError("lookup_timeout must be above zero")
        self._verifier = verifier
        self._lookup = lookup
        self._policy = policy
        self._clock = clock or (lambda: datetime.now(UTC))
        self._lookup_timeout = lookup_timeout
        # Refuses by raising; returning means the caller holds the service credential.
        self._trusted_check = trusted_check

    async def resolve(self, request: Request, *, trusted_only: bool) -> Caller:
        path, method = _route(request), request.method
        if trusted_only:
            return self._trusted(request, path, method)

        # Authenticate first: an anonymous caller must learn nothing about the store's health.
        token = _bearer(request)
        if token is None:
            log.info(
                "auth_refused",
                category="security",
                outcome="denied",
                reason="service_token_missing",
                route=path,
                method=method,
            )
            raise _unauthorized()
        try:
            claims = self._verifier.verify(token)
        except InvalidServiceToken:  # the verifier has logged the error type
            log.info(
                "auth_refused",
                category="security",
                outcome="denied",
                reason="invalid_service_token",
                route=path,
                method=method,
            )
            raise _unauthorized() from None

        started = time.monotonic()
        view: SessionView | None = None
        problem: str | None = None
        tenants = claims.tenant_uids
        try:
            async with asyncio.timeout(self._lookup_timeout), self._lookup() as lookup:
                view = await lookup.session(claims.session_uid)
                problem = self._problem(view, claims.user_uid)
                if problem is None and view is not None:
                    # Narrow, never widen: only tenants the token names AND the user has now, for
                    # staff too (ADR-0008): a member removed from the super tenant stops seeing
                    # everything at once, not when the token expires.
                    tenants = tenants & await lookup.tenant_uids(view.user_uid)
        except Exception as exc:  # fail closed on anything, a timeout included
            # Type only: the message can carry SQL parameters.
            log.error(
                "session_lookup_failed",
                reason="lookup_timeout" if isinstance(exc, TimeoutError) else "store_unavailable",
                error=type(exc).__name__,
                duration_ms=_ms(started),
                session_id=str(claims.session_uid),
                route=path,
                method=method,
            )
            raise _unavailable() from exc

        if problem is not None or view is None:
            log.info(
                "auth_refused",
                category="security",
                outcome="denied",
                reason=problem,
                token_user_id=str(claims.user_uid),
                session_id=str(claims.session_uid),
                route=path,
                method=method,
            )
            raise _unauthorized()

        if view.user_type != UserType.INTERNAL and not tenants:
            log.info(
                "access_denied",
                category="security",
                outcome="denied",
                reason="no_tenant",
                user_id=str(view.user_uid),
                session_id=str(view.uid),
                route=path,
                method=method,
            )
            raise _forbidden()

        return Caller(
            user_uid=view.user_uid,
            user_type=view.user_type,
            tenant_uids=frozenset(tenants),
            session_uid=view.uid,
            idp_user_id=None,  # a service token names the internal user only
            trusted_service=False,
        )

    def _trusted(self, request: Request, path: str, method: str) -> Caller:
        check = self._trusted_check
        if check is None:
            log.error(
                "access_denied",
                category="security",
                outcome="failure",
                reason="trusted_service_unconfigured",
                route=path,
                method=method,
            )
            raise _forbidden()
        try:
            returned = check(request)
            if inspect.isawaitable(returned):
                # An ``async def`` check: nothing ran and nothing was refused. Never an allow.
                if inspect.iscoroutine(returned):
                    returned.close()
                raise _AsyncTrustedCheckError("the trusted check must not be async")
        except _AsyncTrustedCheckError:
            log.error(
                "access_denied",
                category="security",
                outcome="failure",
                reason="trusted_check_failed",
                error="AsyncTrustedCheck",
                route=path,
                method=method,
            )
            raise _forbidden() from None
        except Exception as exc:  # a refusal (HTTPException) or a crash: neither is an allow
            # A refusal is a decision (INFO, denied); a check that crashed is a failure (ERROR).
            reason = getattr(exc, "reason", None)
            if isinstance(exc, HTTPException) or (isinstance(reason, str) and reason):
                log.info(
                    "access_denied",
                    category="security",
                    outcome="denied",
                    reason=reason if isinstance(reason, str) and reason else "trusted_check_failed",
                    error=type(exc).__name__,
                    route=path,
                    method=method,
                )
            else:
                log.error(
                    "access_denied",
                    category="security",
                    outcome="failure",
                    reason="trusted_check_failed",
                    error=type(exc).__name__,
                    route=path,
                    method=method,
                    exc_info=True,
                )
            raise
        if isinstance(returned, str) and returned:
            return replace(TRUSTED_CALLER, service_name=returned)
        return TRUSTED_CALLER

    def _problem(self, view: SessionView | None, token_user: uuid.UUID) -> str | None:
        if view is None:
            return "unknown_session"
        if view.user_uid != token_user:
            return "user_mismatch"
        return session_problem(view, self._policy, self._clock())


__all__ = [
    "DEFAULT_LOOKUP_TIMEOUT_SECONDS",
    "DbSessionLookup",
    "ServiceTokenResolver",
    "SessionLookup",
    "SessionLookupProvider",
    "TrustedCheck",
    "db_session_lookup",
]
