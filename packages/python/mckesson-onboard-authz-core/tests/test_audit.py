"""The start-up audit: an app that would leave a route open refuses to start."""

from __future__ import annotations

import pytest
from fastapi import APIRouter, Depends, FastAPI, WebSocket
from starlette.responses import PlainTextResponse

from authz_core.audit import AuthzConfigError, assert_routes_declared, mark_public
from authz_core.declarations import declaration_of, public, requires
from testing.helpers import new_app


def declared_app() -> FastAPI:
    app, _ = new_app()

    @app.get("/health")
    @public
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


def no_docs(app: FastAPI) -> FastAPI:
    app.openapi_url = app.docs_url = app.redoc_url = app.swagger_ui_oauth2_redirect_url = None
    app.router.routes[:] = [r for r in app.router.routes if getattr(r, "path", "") == "/health"]
    return app


def test_audit_accepts_a_fully_declared_app() -> None:
    # It answers by not raising: the assert says so (and the refusal tests below show it can).
    assert assert_routes_declared(declared_app(), docs_ok=True) is None


def test_audit_refuses_undeclared_route() -> None:
    app = declared_app()
    router = APIRouter()

    @router.get("/forgotten")
    async def forgotten() -> dict[str, str]:
        return {"ok": "never"}

    app.include_router(router, prefix="/api")  # found inside an included router too
    with pytest.raises(AuthzConfigError, match="/api/forgotten"):
        assert_routes_declared(app, docs_ok=True)


def test_audit_refuses_app_without_interceptor() -> None:
    app = FastAPI()

    @app.get("/health")
    @public
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    with pytest.raises(AuthzConfigError, match="Interceptor"):
        assert_routes_declared(app, docs_ok=True)


def test_audit_refuses_interceptor_in_dependency_overrides() -> None:
    app, interceptor = new_app()
    app.dependency_overrides[interceptor] = lambda: None
    with pytest.raises(AuthzConfigError, match="dependency_overrides"):
        assert_routes_declared(app, docs_ok=True)


def test_audit_refuses_route_added_before_the_interceptor() -> None:
    app = FastAPI()

    @app.get("/early")
    @requires("case.view")
    async def early() -> dict[str, str]:
        return {"ok": "early"}

    _, interceptor = new_app()

    app.router.dependencies.append(Depends(interceptor))  # too late for /early
    with pytest.raises(AuthzConfigError, match="/early"):
        assert_routes_declared(app, docs_ok=True)


def test_audit_refuses_mounted_app_websocket_and_open_docs() -> None:
    mounted = no_docs(declared_app())
    mounted.mount("/static", PlainTextResponse("x"))
    with pytest.raises(AuthzConfigError, match="/static"):
        assert_routes_declared(mounted)

    sockets = no_docs(declared_app())

    @sockets.websocket("/ws")
    async def ws(websocket: WebSocket) -> None:
        await websocket.close()

    with pytest.raises(AuthzConfigError, match="/ws"):
        assert_routes_declared(sockets)

    with pytest.raises(AuthzConfigError, match="docs_ok"):
        assert_routes_declared(declared_app())  # /docs and /openapi.json are on by default


def test_audit_allows_docs_with_docs_ok() -> None:
    assert_routes_declared(declared_app(), docs_ok=True)
    assert_routes_declared(no_docs(declared_app()))  # or switch them off


def test_mark_public_declares_library_routes_only() -> None:
    app = declared_app()
    library = APIRouter()

    @library.get("/auth/login")
    async def login() -> dict[str, str]:
        return {"ok": "login"}

    @library.get("/auth/session/extend")
    async def extend() -> dict[str, str]:
        return {"ok": "extend"}

    @library.get("/auth/admin")
    @requires("admin.x")
    async def admin() -> dict[str, str]:
        return {"ok": "admin"}

    app.include_router(library)
    mark_public(app, paths=["/auth/login"], prefixes=["/auth/session"])
    assert declaration_of(login) is not None and declaration_of(login).kind == "public"  # type: ignore[union-attr]
    assert declaration_of(extend).kind == "public"  # type: ignore[union-attr]
    assert declaration_of(admin).kind == "all"  # type: ignore[union-attr]  # left alone
    assert_routes_declared(app, docs_ok=True)
