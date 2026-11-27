"""Deny by default: every route declares who may call it, and a forgotten one is refused."""

from __future__ import annotations

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from session_core.guard import (
    PUBLIC_ATTR,
    REQUIRES_ATTR,
    TRUSTED_ATTR,
    GuardConfigError,
    _flatten,
    assert_guarded,
)

from app.config import Settings
from app.main import create_app

TOKEN = "t" * 24
SECRET = {"x-service-token": TOKEN}


def _app(**overrides: object):  # type: ignore[no-untyped-def]
    return create_app(
        Settings(
            database_url="postgresql://u:p@localhost:1/none",
            service_token=TOKEN,
            **overrides,  # type: ignore[arg-type]
        )
    )


def _routes(app) -> list[APIRoute]:  # type: ignore[no-untyped-def]
    # Newer FastAPI keeps an included router as one entry: look inside it.
    return [r for r in _flatten(app.routes) if isinstance(r, APIRoute)]


def test_every_route_declares_who_may_call_it() -> None:
    routes = _routes(_app())
    assert len(routes) >= 25  # the real routes, not just /health and /ready
    for route in routes:
        declared = (
            getattr(route.endpoint, PUBLIC_ATTR, False)
            or getattr(route.endpoint, REQUIRES_ATTR, None)
            or getattr(route.endpoint, TRUSTED_ATTR, False)
        )
        assert declared, f"{route.methods} {route.path} declares nothing"


def test_only_health_and_ready_are_public() -> None:
    public = {r.path for r in _routes(_app()) if getattr(r.endpoint, PUBLIC_ATTR, False)}
    assert public == {"/health", "/ready"}


def test_the_service_starts_only_if_the_guard_covers_every_route() -> None:
    assert_guarded(_app())  # create_app already did this; here it must also hold a second time


def test_a_route_added_without_a_declaration_is_refused_at_startup() -> None:
    app = _app()

    async def forgotten() -> dict[str, str]:
        return {"ok": "should never be reached"}

    app.add_api_route("/forgotten", forgotten, methods=["GET"])
    with pytest.raises(GuardConfigError):
        assert_guarded(app)


def test_a_route_added_without_a_declaration_is_403_even_with_the_service_secret() -> None:
    app = _app()

    async def forgotten() -> dict[str, str]:
        return {"ok": "should never be reached"}

    app.add_api_route("/forgotten", forgotten, methods=["GET"])
    client = TestClient(app, raise_server_exceptions=False)
    assert client.get("/forgotten", headers=SECRET).status_code == 403
    assert client.get("/forgotten").status_code == 403


def test_a_users_bearer_token_does_not_open_a_trusted_service_route() -> None:
    client = TestClient(_app())
    response = client.get("/users", headers={"Authorization": "Bearer not-the-service-secret"})
    assert response.status_code == 401
    assert response.json()["code"] == "unauthorized"


def test_the_built_in_docs_are_off_by_default() -> None:
    client = TestClient(_app())
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert client.get(path).status_code == 404, path


def test_the_built_in_docs_can_be_switched_on() -> None:
    client = TestClient(_app(enable_docs=True))
    assert client.get("/openapi.json").status_code == 200


def test_a_refused_service_call_is_logged_without_the_credential(
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = TestClient(_app())
    with caplog.at_level("WARNING", logger="user_service"):
        assert (
            client.get("/users", headers={"x-service-token": "wrong-secret-value"}).status_code
            == 401
        )
    assert "access_denied reason=service_token_rejected route=/users" in caplog.text
    assert "wrong-secret-value" not in caplog.text
