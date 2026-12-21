"""Every route declares who may call it, and an undeclared one stops the service starting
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

BFF_KEY = "b" * 24
RUNNER_KEY = "r" * 24
URL = "postgresql://x@localhost:1/none"


class NobodyKnown:
    async def permission_codes(self, user_uid: Any) -> frozenset[str]:
        return frozenset()


def app_with(tokens: bool = True, **settings: bool) -> FastAPI:
    keys = {"bff-internal": BFF_KEY, "workflow-runner": RUNNER_KEY} if tokens else {}
    return create_app(
        Settings(database_url=URL, service_tokens=keys, **settings), identity=NobodyKnown()
    )


def endpoints(app: FastAPI) -> list[tuple[str, Any]]:
    """(path, handler) of every served route, as the start-up check reads them."""
    return [(e.path, e.api.endpoint) for e in _entries(app.routes) if e.api is not None]


def test_every_route_declares_who_may_call_it() -> None:
    app = app_with()
    routes = endpoints(app)
    assert len(routes) > 30
    assert all(declaration_of(handler) is not None for _, handler in routes)
    assert_routes_declared(app)


def test_only_health_and_readiness_are_public() -> None:
    public = {
        path
        for path, handler in endpoints(app_with())
        if (d := declaration_of(handler)) is not None and d.kind == "public"
    }
    assert public == {"/health", "/ready"}


def test_every_trusted_route_names_its_callers() -> None:
    unnamed = [
        path
        for path, handler in endpoints(app_with())
        if (d := declaration_of(handler)) is not None
        and d.kind == "trusted_service"
        and not d.callers
    ]
    assert unnamed == [], "a bare @trusted_service means any holder of any key"


def test_the_configurator_is_for_the_staff_bff_and_the_read_api_for_the_runner() -> None:
    callers: dict[str, set[str]] = {"configurator": set(), "catalog": set()}
    for path, handler in endpoints(app_with()):
        declared = declaration_of(handler)
        if declared is None or declared.kind != "trusted_service":
            continue
        admin = path.startswith(("/configurator", "/case-views"))  # the staff BFF edits both
        kind = "configurator" if admin else "catalog"
        callers[kind].add(",".join(declared.callers))
    assert callers == {"configurator": {"bff-internal"}, "catalog": {"workflow-runner"}}


def test_a_route_added_without_a_declaration_stops_the_service_starting() -> None:
    app = app_with()

    @app.get("/forgotten")
    async def forgotten() -> dict[str, str]:
        return {"oops": "no declaration"}

    with pytest.raises(AuthzConfigError, match="/forgotten"):
        assert_routes_declared(app)


def test_without_a_configured_key_every_trusted_call_is_refused() -> None:
    with TestClient(app_with(tokens=False)) as client:
        assert client.get("/workflow-steps?uids=").status_code == 401
        assert (
            client.get("/workflow-steps?uids=", headers={"X-Service-Token": RUNNER_KEY}).status_code
            == 401
        )
        assert client.get("/health").status_code == 200


def test_a_key_opens_only_the_routes_that_name_its_caller() -> None:
    with TestClient(app_with()) as client:
        # the runner's key on the Configurator, the BFF's key on the read API: both refused
        on_configurator = client.get(
            "/configurator/workflows", headers={"X-Service-Token": RUNNER_KEY}
        )
        assert on_configurator.status_code == 403
        assert (
            on_configurator.json()["error"]["reference"] == on_configurator.headers["x-request-id"]
        )
        on_catalog = client.get("/event-definitions", headers={"X-Service-Token": BFF_KEY})
        assert on_catalog.status_code == 403
        assert (
            client.get("/event-definitions", headers={"X-Service-Token": "x" * 24}).status_code
            == 401
        )


def test_the_built_in_docs_are_off_unless_asked_for() -> None:
    with TestClient(app_with()) as client:
        assert client.get("/openapi.json").status_code == 404
        assert client.get("/docs").status_code == 404
