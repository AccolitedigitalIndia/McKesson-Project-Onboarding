"""The start-up audit: refuse to boot an app that would leave a route unguarded.

Call ``assert_routes_declared(app)`` once, after every route is added. ``mark_public`` declares
routes that come from a library and cannot be decorated (the sign-in routes of ``auth-core``).
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute

from authz_core.declarations import declaration_of, public
from authz_core.interceptor import Interceptor


class AuthzConfigError(Exception):
    """The app is wired in a way that would leave a route unguarded (found at start-up)."""


def assert_routes_declared(app: FastAPI, *, docs_ok: bool = False) -> None:
    """Refused: an app without an ``Interceptor`` in its dependencies, an interceptor replaced
    through ``dependency_overrides``, a route the interceptor does not run for (added before it was
    registered), a route with no declaration, and any route an app-level dependency never runs for
    (a mounted app or ``StaticFiles``, a plain Starlette route, a WebSocket). FastAPI's own
    ``/docs``, ``/redoc`` and ``/openapi.json`` are allowed only with ``docs_ok`` (they are meant
    to be public; or switch them off).
    """
    interceptors = [
        d.dependency for d in app.router.dependencies if isinstance(d.dependency, Interceptor)
    ]
    if not interceptors:
        raise AuthzConfigError("the Interceptor is not in the app's dependencies")
    if any(i in app.dependency_overrides for i in interceptors):
        raise AuthzConfigError("the Interceptor is replaced in dependency_overrides")
    docs = {
        app.openapi_url,
        app.docs_url,
        app.redoc_url,
        app.swagger_ui_oauth2_redirect_url,
    } - {None}
    for entry in _entries(app.routes):
        if entry.api is not None:
            if declaration_of(entry.api.endpoint) is None:
                raise AuthzConfigError(
                    f"route {entry.path} has no @public, @authenticated, @requires, "
                    "@requires_any or @trusted_service"
                )
            if entry.dependant is None or not _runs(entry.dependant, interceptors):
                raise AuthzConfigError(
                    f"route {entry.path} is not behind the Interceptor "
                    "(added before it was registered?)"
                )
        elif entry.path in docs:
            if not docs_ok:
                raise AuthzConfigError(
                    f"{entry.path} is open to everyone: disable it or pass docs_ok"
                )
        else:
            raise AuthzConfigError(
                f"route {entry.path} ({entry.kind}) is not behind the Interceptor"
            )


def mark_public(app: FastAPI, *, paths: Iterable[str] = (), prefixes: Iterable[str] = ()) -> None:
    """Declare ``@public`` the routes we cannot decorate: an exact path or a path prefix (the path
    as served, with the prefix of an included router). A route that already declared something is
    left alone."""
    exact = set(paths)
    starts = tuple(prefixes)
    for entry in _entries(app.routes):
        if entry.api is None or declaration_of(entry.api.endpoint) is not None:
            continue
        if entry.path in exact or (starts and entry.path.startswith(starts)):
            public(entry.api.endpoint)


def _runs(dependant: Dependant, interceptors: Sequence[Interceptor]) -> bool:
    if any(dependant.call is i for i in interceptors):
        return True
    return any(_runs(sub, interceptors) for sub in dependant.dependencies)


@dataclass(frozen=True)
class _Entry:
    """One route as the app serves it: its path, and for an API route its dependency tree."""

    path: str
    kind: str
    api: APIRoute | None = None
    dependant: Dependant | None = None


def _entries(routes: Sequence[Any]) -> Iterator[_Entry]:
    """Every route of an app, those of included routers spliced in, with the served path.

    FastAPI up to about 0.15x copies an included router's routes into the app (each one an
    ``APIRoute`` that carries the app's dependencies). Newer versions keep the router as one entry
    (``original_router``) and build each served route lazily (``effective_candidates``), with
    the prefix and the app's dependencies applied there. Both are handled.
    """
    for route in routes:
        candidates = getattr(route, "effective_candidates", None)
        if callable(candidates):
            yield from _effective(route)
        elif getattr(route, "original_router", None) is not None:
            # An included router without the lazy view: read its own routes (fails closed if their
            # dependency tree does not show the interceptor).
            yield from _entries(route.original_router.routes)
        elif isinstance(route, APIRoute):
            yield _Entry(route.path, "APIRoute", route, route.dependant)
        else:
            yield _Entry(getattr(route, "path", "?"), type(route).__name__)


def _effective(included: Any) -> Iterator[_Entry]:
    found = [*included.effective_candidates()]
    low_priority = getattr(included, "effective_low_priority_routes", None)
    if callable(low_priority):
        found.extend(low_priority())
    for candidate in found:
        if callable(getattr(candidate, "effective_candidates", None)):
            yield from _effective(candidate)
            continue
        original = getattr(candidate, "original_route", None)
        if isinstance(original, APIRoute):
            path = getattr(candidate, "path", None) or original.path
            yield _Entry(path, "APIRoute", original, getattr(candidate, "dependant", None))
        else:
            served = getattr(candidate, "starlette_route", None) or original
            yield _Entry(getattr(served, "path", "?"), type(original).__name__)
