"""Deny by default: a route with no authorization stops the service from starting."""

from __future__ import annotations

import pytest
from app.deps import require_permission
from app.main import app as real_app
from app.route_audit import (
    AUTHENTICATED_ONLY_PATHS,
    PUBLIC_PATHS,
    RouteAuditError,
    assert_routes_authorized,
)
from app.staff_access import require_role
from auth_core.session_login import CurrentSession
from fastapi import Depends, FastAPI
from fastapi.routing import APIRoute


def _app(**kwargs: object) -> FastAPI:
    return FastAPI(docs_url=None, redoc_url=None, openapi_url=None, **kwargs)  # type: ignore[arg-type]


def test_the_real_app_passes_the_audit() -> None:
    assert_routes_authorized(real_app, docs_ok=True)


def test_every_route_of_the_real_app_is_listed_or_authorized() -> None:
    from app.route_audit import _authorizes, _flatten

    seen = 0
    for route in _flatten(real_app.routes):
        if not isinstance(route, APIRoute):
            continue
        seen += 1
        if route.path not in PUBLIC_PATHS | AUTHENTICATED_ONLY_PATHS:
            assert _authorizes(route.dependant), route.path
    assert seen >= 5  # the loop looked at the real routes, not at nothing


def test_a_route_with_no_authorization_stops_the_start() -> None:
    app = _app()

    @app.get("/forgotten")
    async def forgotten() -> dict[str, str]:
        return {}

    with pytest.raises(RouteAuditError, match="/forgotten"):
        assert_routes_authorized(app)


def test_a_route_that_only_needs_a_sign_in_is_not_enough() -> None:
    """Any signed-in user would reach it: it must name a permission or a role."""
    app = _app()

    @app.get("/cases")
    async def cases(session: CurrentSession) -> dict[str, str]:
        return {}

    with pytest.raises(RouteAuditError, match="/cases"):
        assert_routes_authorized(app)


def test_a_permission_check_authorizes_a_route() -> None:
    app = _app()

    @app.get("/cases", dependencies=[Depends(require_permission("case.view"))])
    async def cases() -> dict[str, str]:
        return {}

    assert_routes_authorized(app)


def test_a_role_check_authorizes_a_route() -> None:
    app = _app()

    @app.get("/settings", dependencies=[Depends(require_role("admin"))])
    async def settings() -> dict[str, str]:
        return {}

    assert_routes_authorized(app)


def test_a_check_in_a_router_dependency_authorizes_its_routes() -> None:
    from fastapi import APIRouter

    app = _app()
    router = APIRouter(dependencies=[Depends(require_permission("roles.manage"))])

    @router.get("/admin/x")
    async def x() -> dict[str, str]:
        return {}

    app.include_router(router)
    assert_routes_authorized(app)


def test_only_the_listed_paths_skip_the_check() -> None:
    assert PUBLIC_PATHS == {
        "/health",
        "/auth/login",
        "/auth/callback",
        "/auth/logout",
        "/auth/session",
        "/auth/session/extend",
        "/auth/me",
    }
    assert AUTHENTICATED_ONLY_PATHS == {"/me/access", "/api/access"}


def test_the_docs_routes_stop_the_start_unless_allowed() -> None:
    app = FastAPI()  # the built-in docs routes are on

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {}

    with pytest.raises(RouteAuditError):
        assert_routes_authorized(app)
    assert_routes_authorized(app, docs_ok=True)


def test_a_mounted_app_stops_the_start() -> None:
    app = _app()
    app.mount("/sub", FastAPI())
    with pytest.raises(RouteAuditError):
        assert_routes_authorized(app)
