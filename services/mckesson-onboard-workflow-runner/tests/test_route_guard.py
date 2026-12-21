"""Every route declares who may call it, and an undeclared one stops the service from starting
(ADR-0007). No database: the guard decides before any route runs."""

from __future__ import annotations

from typing import Any

import pytest
from authz_core import AuthzConfigError, assert_routes_declared, declaration_of
from authz_core.audit import _entries
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from testing.support import SERVICES

TOKEN = "t" * 24
URL = "postgresql://x@localhost:1/none"


def app_with(token: str | None = TOKEN, **settings: bool) -> FastAPI:
    tokens = {} if token is None else {"bff-internal": token, "event-source": "e" * 24}
    return create_app(Settings(database_url=URL, service_tokens=tokens, **SERVICES, **settings))


def endpoints(app: FastAPI) -> list[tuple[str, Any]]:
    """(path, handler) of every served route, however this FastAPI version keeps included routers
    (the audit's own reader, so the test sees what the start-up check sees)."""
    return [(e.path, e.api.endpoint) for e in _entries(app.routes) if e.api is not None]


def test_every_route_declares_who_may_call_it() -> None:
    app = app_with(console_api_enabled=True)
    routes = endpoints(app)
    assert len(routes) > 15  # the runner has no /configurator any more
    assert all(declaration_of(handler) is not None for _, handler in routes)
    assert_routes_declared(app)


def test_only_health_and_readiness_are_public() -> None:
    app = app_with(console_api_enabled=True)
    public = {
        path
        for path, handler in endpoints(app)
        if (d := declaration_of(handler)) is not None and d.kind == "public"
    }
    assert public == {"/health", "/ready"}


def test_a_route_added_without_a_declaration_stops_the_service_starting() -> None:
    app = app_with()

    @app.get("/forgotten")
    async def forgotten() -> dict[str, str]:
        return {"oops": "no declaration"}

    with pytest.raises(AuthzConfigError, match="/forgotten"):
        assert_routes_declared(app)


def test_a_route_with_no_declaration_is_refused_when_it_is_called_anyway() -> None:
    app = app_with()

    @app.get("/forgotten")
    async def forgotten() -> dict[str, str]:
        return {"oops": "no declaration"}

    with TestClient(app) as client:
        response = client.get("/forgotten", headers={"X-Service-Token": TOKEN})
    assert response.status_code == 403


def test_without_a_configured_token_every_trusted_call_is_refused() -> None:
    with TestClient(app_with(token=None)) as client:
        assert client.get("/tasks").status_code == 401
        assert client.get("/tasks", headers={"X-Service-Token": TOKEN}).status_code == 401
        assert client.get("/health").status_code == 200


def test_the_built_in_docs_are_off_unless_asked_for() -> None:
    with TestClient(app_with()) as client:
        assert client.get("/openapi.json").status_code == 404
        assert client.get("/docs").status_code == 404


def test_a_key_opens_only_the_routes_that_name_its_caller() -> None:
    other = "e" * 24  # the event-source key (app_with)
    with TestClient(app_with()) as client:
        refused = client.get("/tasks", headers={"X-Service-Token": other})
        assert refused.status_code == 403
        assert refused.json()["error"]["reference"] == refused.headers["x-request-id"]
        assert client.get("/tasks", headers={"X-Service-Token": "x" * 24}).status_code == 401


def test_the_event_door_admits_the_bff_and_the_event_source_and_nothing_else() -> None:
    app = app_with()
    admitted = {
        path: declaration_of(handler).callers  # type: ignore[union-attr]
        for path, handler in endpoints(app)
        if path == "/events"
    }
    assert admitted == {"/events": ("bff-internal", "event-source")}


def test_the_bounce_route_admits_only_the_customer_bff() -> None:
    app = app_with()
    admitted = {
        path: declaration_of(handler).callers  # type: ignore[union-attr]
        for path, handler in endpoints(app)
        if path == "/invitation-bounces"
    }
    assert admitted == {"/invitation-bounces": ("bff-customer",)}


def test_every_trusted_route_names_its_callers() -> None:
    app = app_with(console_api_enabled=True)
    unnamed = [
        path
        for path, handler in endpoints(app)
        if (d := declaration_of(handler)) is not None
        and d.kind == "trusted_service"
        and not d.callers
    ]
    assert unnamed == [], "a bare @trusted_service means any holder of any key"
