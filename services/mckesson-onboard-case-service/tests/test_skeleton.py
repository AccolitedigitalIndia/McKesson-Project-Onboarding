"""The service shell: health, readiness, deny by default, one key per calling service."""

from __future__ import annotations

import pytest
from authz_core import AuthzConfigError, assert_routes_declared, trusted_service_for
from fastapi.testclient import TestClient

from app.callers import BFF_INTERNAL, KNOWN_CALLERS, WORKFLOW_RUNNER
from app.config import MIN_TOKEN_LENGTH, Settings
from app.main import create_app
from testing.helpers import SERVICE_HEADERS, make_settings


def test_health_is_public_and_ready_is_503_without_a_database() -> None:
    client = TestClient(create_app(make_settings()))
    assert client.get("/health").json()["status"] == "ok"
    ready = client.get("/ready")
    assert ready.status_code == 503
    assert ready.json()["code"] == "not_ready"


def test_a_route_that_declares_nothing_stops_the_service_starting() -> None:
    app = create_app(make_settings())
    app.add_api_route("/forgotten", lambda: {}, methods=["GET"])
    with pytest.raises(AuthzConfigError):
        assert_routes_declared(app, docs_ok=False)


def test_the_known_callers_are_the_runner_and_the_staff_api() -> None:
    assert KNOWN_CALLERS == {WORKFLOW_RUNNER, BFF_INTERNAL}


def test_settings_refuse_no_key_a_short_key_and_an_unknown_caller() -> None:
    url = "postgresql://u:p@localhost:1/none"
    with pytest.raises(RuntimeError, match="CASE_SERVICE_TOKENS"):
        Settings(database_url=url, service_tokens={})
    with pytest.raises(RuntimeError, match="at least"):
        Settings(database_url=url, service_tokens={WORKFLOW_RUNNER: "x" * (MIN_TOKEN_LENGTH - 1)})
    with pytest.raises(RuntimeError, match="unknown caller"):
        Settings(database_url=url, service_tokens={"stranger": "x" * MIN_TOKEN_LENGTH})


def test_the_app_refuses_calls_with_no_key_a_wrong_key_and_the_key_of_no_route() -> None:
    app = create_app(make_settings())

    @app.get("/probe")
    @trusted_service_for(WORKFLOW_RUNNER)
    async def probe() -> dict[str, str]:
        return {"ok": "yes"}

    client = TestClient(app)
    assert client.get("/probe").status_code == 401
    assert client.get("/probe", headers={"x-service-token": "w" * 30}).status_code == 401
    assert client.get("/probe", headers=SERVICE_HEADERS).status_code == 200


def test_a_key_that_is_not_the_one_a_route_names_is_a_403_service_not_allowed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Another service's key (valid, but not named by the route) is refused, and the one
    ``access_denied`` line names the service, never the key."""
    from structlog.testing import capture_logs

    other = "other-service"
    # A second caller does not exist yet: let the settings know one for this test only.
    monkeypatch.setattr("app.config.KNOWN_CALLERS", KNOWN_CALLERS | {other})
    keys = {WORKFLOW_RUNNER: "r" * MIN_TOKEN_LENGTH, other: "o" * MIN_TOKEN_LENGTH}
    app = create_app(make_settings(service_tokens=keys))

    @app.get("/probe-runner")
    @trusted_service_for(WORKFLOW_RUNNER)
    async def runner_only() -> dict[str, str]:
        return {"ok": "yes"}

    client = TestClient(app)
    with capture_logs() as logs:
        refused = client.get("/probe-runner", headers={"x-service-token": keys[other]})
    assert refused.status_code == 403
    [denied] = [e for e in logs if e["event"] == "access_denied"]
    assert denied["reason"] == "service_not_allowed" and denied["service"] == other
    assert keys[other] not in repr(logs)
    assert (
        client.get("/probe-runner", headers={"x-service-token": keys[WORKFLOW_RUNNER]}).status_code
        == 200
    )


def test_an_unhandled_error_is_the_shared_envelope_with_a_reference() -> None:
    """No catch-all of this service's own (ADR-0005): the correlation middleware answers with the
    standard envelope, and its reference is the request id."""
    app = create_app(make_settings())

    @app.get("/boom")
    @trusted_service_for(WORKFLOW_RUNNER)
    async def boom() -> dict[str, str]:
        raise RuntimeError("secret detail that must not reach the caller")

    response = TestClient(app, raise_server_exceptions=False).get("/boom", headers=SERVICE_HEADERS)
    assert response.status_code == 500
    error = response.json()["error"]
    assert set(error) == {"code", "message", "reference"}
    assert error["reference"] == response.headers["x-request-id"]
    assert "secret detail" not in response.text
