"""Server-side authorization for this BFF: deny by default, on every route (Epic E5, MPL-351).

Every route declares who may call it, with a decorator placed under the ``@router.get(...)`` line:

* ``@public``: no sign-in needed (health, the sign-in screens, hooks that verify themselves).
* ``@authenticated``: any signed-in user, whatever their role (``/me``: a user with no role yet
  must still be able to see the "pending role" screen).
* ``@requires("a", "b")``: the user needs ALL of these permission codes.
* ``@requires_any("a", "b")``: the user needs AT LEAST ONE (routes both customers and staff use).

``RouteAuthorization`` is registered once on the application and runs before every route. A route
that declared nothing is refused (403) and logged, and ``assert_routes_declared`` stops the start-up
of an app that holds one, so a forgotten decorator denies, it never exposes.

**Where the permissions come from.** With ``SESSION_BACKEND=db`` the session names the
``onboard.user`` row, and the permissions of that user (the matrix: ``permission_matrix`` in
``mckesson_db``) are read from the database on every call, so a removed role stops working at once.
A caller with no user row is refused (never allowed on a guess), and a store failure is 503.
With the in-memory login or a Bearer token there is no permission data: the declaration is still
required and the user must still be signed in, but the permission codes are not evaluated (the
customer-ownership checks in ``app.access`` still apply). That gap is logged at start-up.

Logging follows ADR-0005: ids and a reason, never a token, an email or a name.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any, Protocol, TypeVar

from app.auth import AUTH_CONTEXT_STATE, AuthContext, resolve_auth_context
from app.db.engine import get_sessionmaker
from app.logging import get_logger
from fastapi import FastAPI, HTTPException, Request
from fastapi.routing import APIRoute
from mckesson_db.constants import UserType
from onboard_logging import AccessDenied
from session_core.permissions import DbPermissionStore

log = get_logger(__name__)

PUBLIC_ATTR = "__authz_public__"
AUTHENTICATED_ATTR = "__authz_authenticated__"
REQUIRES_ATTR = "__authz_requires__"
REQUIRES_ANY_ATTR = "__authz_requires_any__"
_DECLARATION_ATTRS = (PUBLIC_ATTR, AUTHENTICATED_ATTR, REQUIRES_ATTR, REQUIRES_ANY_ATTR)

F = TypeVar("F", bound=Callable[..., Any])


class AuthzConfigError(Exception):
    """The app is wired in a way that would leave a route unguarded (found at start-up)."""


def _already_declared(fn: Callable[..., Any]) -> bool:
    return any(getattr(fn, attr, None) for attr in _DECLARATION_ATTRS)


def _codes(codes: Sequence[str]) -> tuple[str, ...]:
    if not codes or not all(isinstance(c, str) and c.strip() for c in codes):
        # An empty list would let every signed-in user through.
        raise ValueError("a permission declaration needs at least one non-empty code")
    return tuple(codes)


def public(fn: F) -> F:
    if _already_declared(fn):
        raise ValueError(f"{fn.__name__} is already declared")
    setattr(fn, PUBLIC_ATTR, True)
    return fn


def authenticated(fn: F) -> F:
    if _already_declared(fn):
        raise ValueError(f"{fn.__name__} is already declared")
    setattr(fn, AUTHENTICATED_ATTR, True)
    return fn


def requires(*codes: str) -> Callable[[F], F]:
    checked = _codes(codes)

    def declare(fn: F) -> F:
        if _already_declared(fn):
            raise ValueError(f"{fn.__name__} is already declared")
        setattr(fn, REQUIRES_ATTR, checked)
        return fn

    return declare


def requires_any(*codes: str) -> Callable[[F], F]:
    checked = _codes(codes)

    def declare(fn: F) -> F:
        if _already_declared(fn):
            raise ValueError(f"{fn.__name__} is already declared")
        setattr(fn, REQUIRES_ANY_ATTR, checked)
        return fn

    return declare


class PermissionSource(Protocol):
    """Where a signed-in user's permission codes are read from, on every call."""

    async def codes_for(self, auth: AuthContext) -> frozenset[str] | None:
        """The user's codes; an empty set when the user has none; None when there is no user row."""
        ...


class DbPermissionSource:
    """The matrix in the database: the roles of ``onboard.user_group`` (staff) or the customer's
    ``primary`` / ``secondary`` role (``user_addon_info``), through session-core."""

    async def codes_for(self, auth: AuthContext) -> frozenset[str] | None:
        if auth.user_uid is None:
            return None
        user_type = UserType.INTERNAL if auth.is_internal else UserType.EXTERNAL
        async with get_sessionmaker()() as db:  # reads only: closing the session releases it
            return frozenset(await DbPermissionStore(db).codes_for_user(auth.user_uid, user_type))


def _forbidden() -> HTTPException:
    # Every refusal below is logged where it happens, with its reason: the handler adds the
    # envelope and the reference, not a second log line.
    return AccessDenied(logged=True)


def _unavailable() -> HTTPException:
    return HTTPException(status_code=503, detail="Service unavailable")


def _ms(started: float) -> float:
    return round((time.monotonic() - started) * 1000, 2)


@dataclass(frozen=True)
class _Declaration:
    kind: str
    codes: tuple[str, ...] = ()


def _declaration(endpoint: Any) -> _Declaration | None:
    if getattr(endpoint, PUBLIC_ATTR, False):
        return _Declaration("public")
    if getattr(endpoint, AUTHENTICATED_ATTR, False):
        return _Declaration("authenticated")
    all_of = getattr(endpoint, REQUIRES_ATTR, None)
    if all_of:
        return _Declaration("all", tuple(all_of))
    any_of = getattr(endpoint, REQUIRES_ANY_ATTR, None)
    if any_of:
        return _Declaration("any", tuple(any_of))
    return None


class RouteAuthorization:
    """Register once: ``app.router.dependencies.append(Depends(RouteAuthorization(...)))``,
    before any route is added (a router copies the app's dependencies when a route is added)."""

    def __init__(
        self,
        source: PermissionSource | None = None,
        enforce_permissions: Callable[[], bool] | None = None,
    ) -> None:
        self._source: PermissionSource = source or DbPermissionSource()
        self._enforce = enforce_permissions or permissions_are_enforced

    async def __call__(self, request: Request) -> None:
        route = request.scope.get("route")
        endpoint = getattr(route, "endpoint", None)
        path = getattr(route, "path_format", None) or "unmatched"
        declaration = _declaration(endpoint)

        if declaration is None:
            log.error("route_undeclared", method=request.method, route=path)
            raise _forbidden()
        if declaration.kind == "public":
            return

        # Authenticate first: an anonymous caller learns nothing about the permission store.
        auth = await resolve_auth_context(request)
        setattr(request.state, AUTH_CONTEXT_STATE, auth)  # the handler's CurrentUser reuses it
        if declaration.kind == "authenticated" or not self._enforce():
            return

        started = time.monotonic()
        try:
            granted = await self._source.codes_for(auth)
        except Exception as exc:  # fail closed on anything
            # Type only: the message can carry SQL parameters.
            log.error(
                "permission_lookup_failed",
                error=type(exc).__name__,
                duration_ms=_ms(started),
                route=path,
            )
            raise _unavailable() from exc

        if granted is None:
            log.warning("access_denied", reason="no_user_row", route=path, method=request.method)
            raise _forbidden()

        needed = declaration.codes
        allowed = (
            all(c in granted for c in needed)
            if declaration.kind == "all"
            else any(c in granted for c in needed)
        )
        if not allowed:
            log.warning(
                "access_denied",
                reason="missing_permission",
                needs="all" if declaration.kind == "all" else "any",
                required=sorted(needed),
                user_id=str(auth.user_uid),
                route=path,
                method=request.method,
            )
            raise _forbidden()


def permissions_are_enforced() -> bool:
    """True when sessions live in the database (``SESSION_BACKEND=db``): only then is there a user
    row to read permissions for."""
    from app.session_backend.select import selected_backend

    return selected_backend() == "db"


def mark_public(app: FastAPI, *, paths: Iterable[str] = (), prefixes: Iterable[str] = ()) -> None:
    """Declare routes we cannot decorate (they come from ``auth-core`` or the sign-in package):
    an exact path or a path prefix. A route that already declared something is left alone."""
    exact = set(paths)
    starts = tuple(prefixes)
    for route in app.routes:
        if not isinstance(route, APIRoute):
            continue
        if _already_declared(route.endpoint):
            continue
        if route.path in exact or (starts and route.path.startswith(starts)):
            setattr(route.endpoint, PUBLIC_ATTR, True)


def assert_routes_declared(app: FastAPI, *, docs_ok: bool = False) -> None:
    """Call once at start-up, after every route is added: refuse a wiring that leaves a route open.

    Refused: an app without the guard, a guard replaced through ``dependency_overrides``, a route
    with no declaration, and any route the app-level guard does not run for (a mounted app, a plain
    Starlette route, a WebSocket). FastAPI's own ``/docs``, ``/redoc`` and ``/openapi.json`` are
    allowed only with ``docs_ok`` (they exist only in a development environment).
    """
    guards = [
        d.dependency
        for d in app.router.dependencies
        if isinstance(d.dependency, RouteAuthorization)
    ]
    if not guards:
        raise AuthzConfigError("RouteAuthorization is not in the app's dependencies")
    if any(g in app.dependency_overrides for g in guards):
        raise AuthzConfigError("RouteAuthorization is replaced in dependency_overrides")
    docs = {
        app.openapi_url,
        app.docs_url,
        app.redoc_url,
        app.swagger_ui_oauth2_redirect_url,
    } - {None}
    for route in _flatten(app.routes):
        path = getattr(route, "path", "?")
        if isinstance(route, APIRoute):
            if _declaration(route.endpoint) is None:
                raise AuthzConfigError(
                    f"route {path} has no @public, @authenticated, @requires or @requires_any"
                )
        elif path in docs:
            if not docs_ok:
                raise AuthzConfigError(f"{path} is open to everyone: disable it or pass docs_ok")
        else:
            raise AuthzConfigError(f"route {path} ({type(route).__name__}) is not behind the guard")


def _flatten(routes: Sequence[Any]) -> Iterator[Any]:
    for route in routes:
        inner = getattr(route, "original_router", None)
        if inner is not None:
            yield from _flatten(inner.routes)
        else:
            yield route
