"""The service-side route guard: deny by default, before every route.

Two parts:

* **Declaration.** A route says what it needs with ``@requires("user.view", ...)``, says it is
  open with ``@public``, or says it is for a trusted internal service with ``@trusted_service``
  (a caller that holds the service's own credential and acts for no user; the service supplies
  the check). The decorators only set an attribute on the function and return it unchanged, so
  their order against ``@router.get(...)`` does not matter.
* **Enforcement.** ``ServiceGuard`` is registered once on the application
  (``FastAPI(dependencies=[Depends(guard)])``) and runs before every ``APIRoute``; call
  ``assert_guarded(app)`` at start-up to refuse anything it cannot cover. A route that declared
  nothing is refused (403) and logged: a forgotten decorator denies, it never exposes.

For a route that needs permissions the guard:

1. reads the ``Authorization: Bearer`` service token and verifies it (``ServiceTokenVerifier``:
   signature, issuer, audience, lifetime): 401 otherwise;
2. loads the session named in the token and applies ``session_problem`` (expired, idle, user no
   longer active): 401 otherwise. The token's user must be the session's user;
3. reads the user's permissions from the database **on this call** (never from the token), so a
   removed permission stops working at once: 403 if one required code is missing;
4. for an external user, narrows the token's tenant list to the tenants the user belongs to **now**
   (active ones), so a removed or disabled tenant stops working at once too, not when the token
   expires. A tenant the token does not name is never added.

A ``@trusted_service`` route runs the service's own check (it raises to refuse) and nothing else:
there is no user, so no ``Caller``. A guard built without that check refuses such a route (403) and
``assert_guarded`` refuses to start with one.

Whatever else goes wrong (no database, a query error) is 503, never an allow. The guard only reads;
it never writes or ends a session (the BFF owns that). It never calls the identity provider.

The verified caller is available to handlers as ``Depends(get_caller)``.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol, TypeVar

from fastapi import FastAPI, HTTPException, Request
from fastapi.routing import APIRoute
from mckesson_db.constants import UserType
from onboard_logging import get_logger
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from session_core.errors import InvalidServiceToken
from session_core.permissions import DbPermissionStore, DbTenantDirectory
from session_core.policy import SessionPolicy
from session_core.sessions import DbSessionStore, SessionView, session_problem
from session_core.tokens import ServiceTokenVerifier

log = get_logger(__name__)

REQUIRES_ATTR = "__requires_permissions__"
PUBLIC_ATTR = "__public_route__"
TRUSTED_ATTR = "__trusted_service_route__"
CALLER_STATE = "caller"

F = TypeVar("F", bound=Callable[..., Any])  # a decorator keeps the function's own signature

DEFAULT_LOOKUP_TIMEOUT_SECONDS = 3.0


class GuardConfigError(Exception):
    """The service is wired in a way that would leave a route unguarded (found at start-up)."""


def requires(*codes: str) -> Callable[[F], F]:
    """Declare the permission codes a route needs (all of them)."""
    if not codes or not all(isinstance(c, str) and c.strip() for c in codes):
        # An empty list would let every signed-in user through.
        raise ValueError("requires() needs at least one non-empty permission code")

    def declare(fn: F) -> F:
        if getattr(fn, PUBLIC_ATTR, False) or getattr(fn, TRUSTED_ATTR, False):
            raise ValueError(f"{fn.__name__} is already declared")
        setattr(fn, REQUIRES_ATTR, tuple(codes))
        return fn

    return declare


def public(fn: F) -> F:
    """Declare a route open to anyone (health checks). Nothing is verified for it."""
    if getattr(fn, REQUIRES_ATTR, None) or getattr(fn, TRUSTED_ATTR, False):
        raise ValueError(f"{fn.__name__} is already declared")
    setattr(fn, PUBLIC_ATTR, True)
    return fn


def trusted_service(fn: F) -> F:
    """Declare a route for a trusted internal service: no user, the service's own check decides."""
    if getattr(fn, REQUIRES_ATTR, None) or getattr(fn, PUBLIC_ATTR, False):
        raise ValueError(f"{fn.__name__} is already declared")
    setattr(fn, TRUSTED_ATTR, True)
    return fn


@dataclass(frozen=True)
class Caller:
    """The verified caller. Holds no token: it must never end up in a log or a response."""

    user_uid: uuid.UUID
    session_uid: uuid.UUID
    user_type: str
    tenant_uids: frozenset[uuid.UUID]
    permissions: frozenset[str]


class Lookup(Protocol):
    """What the guard reads. It never writes."""

    async def session(self, session_uid: uuid.UUID) -> SessionView | None: ...

    async def permission_codes(self, user_uid: uuid.UUID, user_type: str) -> set[str]: ...

    async def tenant_uids(self, user_uid: uuid.UUID) -> frozenset[uuid.UUID]: ...


LookupProvider = Callable[[], AbstractAsyncContextManager[Lookup]]


class DbLookup:
    """``onboard.user_session`` and the permissions of the user, on one ``AsyncSession``."""

    def __init__(self, db: AsyncSession) -> None:
        self._sessions = DbSessionStore(db)
        self._permissions = DbPermissionStore(db)
        self._tenants = DbTenantDirectory(db)

    async def session(self, session_uid: uuid.UUID) -> SessionView | None:
        return await self._sessions.get(session_uid)

    async def permission_codes(self, user_uid: uuid.UUID, user_type: str) -> set[str]:
        return await self._permissions.codes_for_user(user_uid, user_type)

    async def tenant_uids(self, user_uid: uuid.UUID) -> frozenset[uuid.UUID]:
        return await self._tenants.tenant_uids(user_uid)


def db_lookup_provider(factory: async_sessionmaker[AsyncSession]) -> LookupProvider:
    """The production provider: a short read-only session per request."""

    @asynccontextmanager
    async def provide() -> AsyncIterator[Lookup]:
        async with factory() as db:  # reads only: closing the session releases it
            yield DbLookup(db)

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


class ServiceGuard:
    """Register once: ``FastAPI(dependencies=[Depends(ServiceGuard(...))])``."""

    def __init__(
        self,
        verifier: ServiceTokenVerifier,
        lookup: LookupProvider,
        policy: SessionPolicy,
        clock: Callable[[], datetime] | None = None,
        lookup_timeout: float = DEFAULT_LOOKUP_TIMEOUT_SECONDS,
        trusted_service_check: Callable[[Request], None] | None = None,
    ) -> None:
        if lookup_timeout <= 0:
            raise ValueError("lookup_timeout must be above zero")
        self._lookup_timeout = lookup_timeout
        # Refuses by raising; returning means the caller holds the service credential.
        self.trusted_service_check = trusted_service_check
        self._verifier = verifier
        self._lookup = lookup
        self._policy = policy
        self._clock = clock or (lambda: datetime.now(UTC))

    async def __call__(self, request: Request) -> None:
        route = request.scope.get("route")
        endpoint = getattr(route, "endpoint", None)
        path = getattr(route, "path_format", None) or "unmatched"

        if getattr(endpoint, PUBLIC_ATTR, False):
            return

        if route is None:
            # Defensive only: registered on the app (``FastAPI(dependencies=[...])``) the guard
            # runs for matched routes, so this cannot happen there. If it is ever called without
            # one (a router mounted differently, a direct call), there is no route to have
            # forgotten to declare: not an alert, and a 404 like any unknown path, not a 403 that
            # would show a guarded route exists.
            log.warning("route_unmatched", method=request.method)
            raise HTTPException(status_code=404, detail="Not Found")

        if getattr(endpoint, TRUSTED_ATTR, False):
            check = self.trusted_service_check
            if check is None:
                log.error("trusted_service_unconfigured", method=request.method, route=path)
                raise _forbidden()
            check(request)  # raises to refuse: nothing else is read, there is no user
            return

        required: tuple[str, ...] | None = getattr(endpoint, REQUIRES_ATTR, None)
        if not required:
            # A matched route that declared nothing: a forgotten decorator, worth an alert.
            log.error("route_undeclared", method=request.method, route=path)
            raise _forbidden()

        # Authenticate first: an anonymous caller must learn nothing about the store's health.
        token = _bearer(request)
        if token is None:
            log.warning("service_token_missing", method=request.method, route=path)
            raise _unauthorized()
        try:
            claims = self._verifier.verify(token)
        except InvalidServiceToken:  # the verifier has logged the reason
            raise _unauthorized() from None

        started = time.monotonic()
        view: SessionView | None = None
        problem: str | None = None
        granted: set[str] = set()
        tenants = claims.tenant_uids
        try:
            async with asyncio.timeout(self._lookup_timeout), self._lookup() as lookup:
                view = await lookup.session(claims.session_uid)
                problem = self._problem(view, claims.user_uid)
                if problem is None and view is not None:
                    granted = await lookup.permission_codes(view.user_uid, view.user_type)
                    if view.user_type != UserType.INTERNAL:
                        # Narrow, never widen: only tenants the token names AND the user has now.
                        tenants = tenants & await lookup.tenant_uids(view.user_uid)
        except Exception as exc:  # fail closed on anything, a timeout included
            # Type only: the message can carry SQL parameters.
            log.error(
                "permission_lookup_failed",
                error=type(exc).__name__,
                duration_ms=_ms(started),
                route=path,
            )
            raise _unavailable() from exc

        if problem is not None or view is None:
            log.warning(
                "access_denied",
                reason=problem,
                token_user_id=str(claims.user_uid),
                session_id=str(claims.session_uid),
                route=path,
            )
            raise _unauthorized()

        if view.user_type != UserType.INTERNAL and not tenants:
            # No tenant left (never in the token, or removed since): a handler must not get an empty
            # tenant set that could be read as "no tenant filter".
            log.warning(
                "access_denied",
                reason="no_tenant",
                user_id=str(view.user_uid),
                session_id=str(view.uid),
                route=path,
            )
            raise _forbidden()

        missing = sorted(code for code in required if code not in granted)
        if missing:
            log.warning(
                "access_denied",
                reason="missing_permission",
                missing=missing,
                user_id=str(view.user_uid),
                session_id=str(view.uid),
                route=path,
            )
            raise _forbidden()

        setattr(
            request.state,
            CALLER_STATE,
            Caller(
                user_uid=view.user_uid,
                session_uid=view.uid,
                user_type=view.user_type,
                tenant_uids=tenants,
                permissions=frozenset(granted),
            ),
        )

    def _problem(self, view: SessionView | None, token_user: uuid.UUID) -> str | None:
        if view is None:
            return "unknown_session"
        if view.user_uid != token_user:
            return "user_mismatch"
        return session_problem(view, self._policy, self._clock())


def get_caller(request: Request) -> Caller:
    """The verified caller of a ``@requires`` route (a ``@public`` route has none)."""
    caller: Caller | None = getattr(request.state, CALLER_STATE, None)
    if caller is None:
        raise _unauthorized()
    return caller


def _ms(started: float) -> float:
    return round((time.monotonic() - started) * 1000, 2)


def assert_guarded(app: FastAPI, *, docs_ok: bool = False, allow_undeclared: bool = False) -> None:
    """Call once at start-up, after every route is added: refuse a wiring that leaves a route open.

    An app-level dependency only runs for ``APIRoute`` routes of that app, so these are open and
    refused here: a mounted app or ``StaticFiles``, a plain Starlette route, a WebSocket route,
    and FastAPI's own ``/docs``, ``/redoc`` and ``/openapi.json`` (allowed with ``docs_ok=True``,
    which says they are meant to be public; or switch them off). Also refused: an app without the
    guard in its dependencies, a guard replaced through ``dependency_overrides``, and (unless
    ``allow_undeclared``) a route with none of ``@requires``, ``@public`` and ``@trusted_service``,
    and a ``@trusted_service`` route when the guard has no check for it.
    """
    guards = [
        d.dependency for d in app.router.dependencies if isinstance(d.dependency, ServiceGuard)
    ]
    if not guards:
        raise GuardConfigError("the ServiceGuard is not in the app's dependencies")
    if any(g in app.dependency_overrides for g in guards):
        raise GuardConfigError("the ServiceGuard is replaced in dependency_overrides")
    docs = {
        app.openapi_url,
        app.docs_url,
        app.redoc_url,
        app.swagger_ui_oauth2_redirect_url,
    } - {None}
    for route in _flatten(app.routes):
        path = getattr(route, "path", "?")
        if isinstance(route, APIRoute):
            trusted = getattr(route.endpoint, TRUSTED_ATTR, False)
            declared = (
                getattr(route.endpoint, PUBLIC_ATTR, False)
                or getattr(route.endpoint, REQUIRES_ATTR, None)
                or trusted
            )
            if not declared and not allow_undeclared:
                raise GuardConfigError(
                    f"route {path} has no @requires, @public or @trusted_service"
                )
            if trusted and not any(g.trusted_service_check is not None for g in guards):
                raise GuardConfigError(
                    f"route {path} is @trusted_service but the guard has no check"
                )
        elif path in docs:
            if not docs_ok:
                raise GuardConfigError(f"{path} is open to everyone: disable it or pass docs_ok")
        else:
            raise GuardConfigError(f"route {path} ({type(route).__name__}) is not behind the guard")


def _flatten(routes: Sequence[Any]) -> Iterator[Any]:
    """The routes of an app with the ones of included routers spliced in.

    Newer FastAPI keeps an included router as one entry that points at the original router
    (``original_router``); older versions copy its routes into the app. Both are handled.
    """
    for route in routes:
        inner = getattr(route, "original_router", None)
        if inner is not None:
            yield from _flatten(inner.routes)
        else:
            yield route
