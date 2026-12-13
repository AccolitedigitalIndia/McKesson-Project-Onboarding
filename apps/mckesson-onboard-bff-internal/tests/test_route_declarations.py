"""Deny by default: a route with no declaration stops the service from starting (MPL-351).

Replaces the legacy route audit tests: the interceptor (authz-core) and `assert_routes_declared`
do the work, and these tests pin the same behaviours for this service's wiring.
"""

from __future__ import annotations

import pytest
from app.authz_wiring import build_interceptor
from app.main import _SESSION_LOGIN_PATHS
from app.main import app as real_app
from auth_core.session_login import CurrentSession
from authz_core import (
    AuthzConfigError,
    assert_routes_declared,
    authenticated,
    declaration_of,
    mark_public,
    requires,
)
from authz_core.audit import _entries
from fastapi import APIRouter, Depends, FastAPI


def _app(**kwargs: object) -> FastAPI:
    """An app wired like the real one (the interceptor first), with docs off."""
    app = FastAPI(
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        dependencies=[Depends(build_interceptor())],
        **kwargs,  # type: ignore[arg-type]
    )
    return app


def test_the_real_app_passes_the_audit() -> None:
    assert_routes_declared(real_app, docs_ok=True)  # create_app already did, without docs


def test_every_route_of_the_real_app_declares_something() -> None:
    seen = 0
    for entry in _entries(real_app.routes):
        if entry.api is None:
            continue
        seen += 1
        assert declaration_of(entry.api.endpoint) is not None, entry.path
    assert seen >= 10  # the loop looked at the real routes, not at nothing


def test_a_route_with_no_declaration_stops_the_start() -> None:
    app = _app()

    @app.get("/forgotten")
    async def forgotten() -> dict[str, str]:
        return {}

    with pytest.raises(AuthzConfigError, match="/forgotten"):
        assert_routes_declared(app)


def test_a_route_that_only_needs_a_sign_in_dependency_is_not_enough() -> None:
    """Any signed-in user would reach it: it must say so (@authenticated) or name a permission."""
    app = _app()

    @app.get("/cases")
    async def cases(session: CurrentSession) -> dict[str, str]:
        return {}

    with pytest.raises(AuthzConfigError, match="/cases"):
        assert_routes_declared(app)


def test_a_permission_declaration_covers_a_route() -> None:
    app = _app()

    @app.get("/cases")
    @requires("case.view")
    async def cases() -> dict[str, str]:
        return {}

    assert_routes_declared(app)


def test_a_declaration_in_a_router_covers_its_routes() -> None:
    app = _app()
    router = APIRouter()

    @router.get("/admin/x")
    @requires("roles.manage")
    async def x() -> dict[str, str]:
        return {}

    app.include_router(router)
    assert_routes_declared(app)


def test_a_route_added_before_the_interceptor_is_not_behind_it() -> None:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/early")
    @authenticated
    async def early() -> dict[str, str]:
        return {}

    app.router.dependencies.append(Depends(build_interceptor()))  # too late for /early
    with pytest.raises(AuthzConfigError, match="/early"):
        assert_routes_declared(app)


def test_only_the_listed_paths_are_public() -> None:
    publics = sorted(
        {
            e.path
            for e in _entries(real_app.routes)
            if e.api is not None
            and (d := declaration_of(e.api.endpoint)) is not None
            and d.kind == "public"
        }
    )
    assert publics == sorted({"/health", *_SESSION_LOGIN_PATHS})
    authenticated_only = sorted(
        {
            e.path
            for e in _entries(real_app.routes)
            if e.api is not None
            and (d := declaration_of(e.api.endpoint)) is not None
            and d.kind == "authenticated"
        }
    )
    assert authenticated_only == ["/api/access", "/me/access"]


def test_mark_public_declares_only_what_it_is_given() -> None:
    app = _app()

    @app.get("/auth/login")
    async def login() -> dict[str, str]:
        return {}

    @app.get("/other")
    async def other() -> dict[str, str]:
        return {}

    mark_public(app, paths=("/auth/login",))
    with pytest.raises(AuthzConfigError, match="/other"):
        assert_routes_declared(app)


def test_the_docs_routes_stop_the_start_unless_allowed() -> None:
    app = FastAPI(dependencies=[Depends(build_interceptor())])  # the built-in docs routes are on
    with pytest.raises(AuthzConfigError):
        assert_routes_declared(app)
    assert_routes_declared(app, docs_ok=True)


def test_a_mounted_app_stops_the_start() -> None:
    app = _app()
    app.mount("/sub", FastAPI())
    with pytest.raises(AuthzConfigError):
        assert_routes_declared(app)
