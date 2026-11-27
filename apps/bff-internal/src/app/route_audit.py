"""Deny by default for this BFF: no route may exist without an authorization (Epic E5, MPL-351).

Every route is authorized by a dependency that checks a permission or a role (``require_permission``
and ``require_role`` mark theirs with ``authorizing``), or it is on one of two short, explicit
lists below. ``assert_routes_authorized`` runs once at start-up, so a route someone adds without
an authorization does not make it past the boot: it can never be reached, which is the same
outcome as refusing it on every call.

* ``PUBLIC_PATHS``: no sign-in needed (health) or the sign-in itself (``auth-core`` and the mock
  federation, which read the session or start one).
* ``AUTHENTICATED_ONLY_PATHS``: any signed-in staff member, whatever their role: the screens that
  tell a user with no role yet (or no access) what happens next.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence
from typing import Any, TypeVar

from fastapi import FastAPI
from fastapi.dependencies.models import Dependant
from fastapi.routing import APIRoute

AUTHORIZES_ATTR = "__authorizes__"

PUBLIC_PATHS = frozenset(
    {
        "/health",
        "/auth/login",
        "/auth/callback",
        "/auth/logout",
        "/auth/session",
        "/auth/session/extend",
        "/auth/me",
    }
)
AUTHENTICATED_ONLY_PATHS = frozenset({"/me/access", "/api/access"})

F = TypeVar("F", bound=Callable[..., Any])


class RouteAuditError(Exception):
    """A route has no authorization (found at start-up)."""


def authorizing(dependency: F) -> F:
    """Mark a dependency as one that refuses callers who lack a permission or a role."""
    setattr(dependency, AUTHORIZES_ATTR, True)
    return dependency


def _authorizes(dependant: Dependant) -> bool:
    if getattr(dependant.call, AUTHORIZES_ATTR, False):
        return True
    return any(_authorizes(sub) for sub in dependant.dependencies)


def assert_routes_authorized(app: FastAPI, *, docs_ok: bool = False) -> None:
    """Refuse a route with no authorization, and any route that is not a plain API route (a mounted
    app, a WebSocket). FastAPI's own ``/docs``, ``/redoc`` and ``/openapi.json`` are allowed only
    with ``docs_ok`` (they exist only in a development environment)."""
    docs = {
        app.openapi_url,
        app.docs_url,
        app.redoc_url,
        app.swagger_ui_oauth2_redirect_url,
    } - {None}
    for route in _flatten(app.routes):
        path = getattr(route, "path", "?")
        if isinstance(route, APIRoute):
            if path in PUBLIC_PATHS or path in AUTHENTICATED_ONLY_PATHS:
                continue
            if not _authorizes(route.dependant):
                raise RouteAuditError(f"route {path} has no permission or role check")
        elif path in docs:
            if not docs_ok:
                raise RouteAuditError(f"{path} is open to everyone: disable it or pass docs_ok")
        else:
            raise RouteAuditError(f"route {path} ({type(route).__name__}) is not an API route")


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
