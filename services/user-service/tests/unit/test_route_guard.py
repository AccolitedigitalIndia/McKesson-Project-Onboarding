"""Deny by default: every route declares who may call it, and a forgotten one is refused."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from authz_core import AuthzConfigError, Caller, Interceptor, assert_routes_declared, declaration_of
from authz_core.audit import _entries
from fastapi import Request
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from structlog.testing import capture_logs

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
    return [e.api for e in _entries(app.routes) if e.api is not None]


def test_every_route_declares_who_may_call_it() -> None:
    routes = _routes(_app())
    assert len(routes) >= 25  # the real routes, not just /health and /ready
    for route in routes:
        assert declaration_of(route.endpoint) is not None, (
            f"{route.methods} {route.path} declares nothing"
        )


def test_only_health_and_ready_are_public() -> None:
    public = {
        r.path
        for r in _routes(_app())
        if (d := declaration_of(r.endpoint)) is not None and d.kind == "public"
    }
    assert public == {"/health", "/ready"}


def test_the_service_starts_only_if_the_guard_covers_every_route() -> None:
    assert_routes_declared(
        _app()
    )  # create_app already did this; here it must also hold a second time


def test_a_route_added_without_a_declaration_is_refused_at_startup() -> None:
    app = _app()

    async def forgotten() -> dict[str, str]:
        return {"ok": "should never be reached"}

    app.add_api_route("/forgotten", forgotten, methods=["GET"])
    with pytest.raises(AuthzConfigError):
        assert_routes_declared(app)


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


def test_a_refused_service_call_is_logged_once_without_the_credential() -> None:
    client = TestClient(_app())
    with capture_logs() as logs:
        response = client.get("/users", headers={"x-service-token": "wrong-secret-value"})
    assert response.status_code == 401
    # ONE structured line per refusal (not a second, text one next to it), with its own reason.
    [denied] = [e for e in logs if e["event"] == "access_denied"]
    assert denied["reason"] == "service_token_rejected"
    assert denied["route"] == "/users" and denied["method"] == "GET"
    assert "wrong-secret-value" not in repr(logs)


def test_a_refused_service_call_carries_a_request_id_and_the_old_body() -> None:
    client = TestClient(_app())
    response = client.get("/users", headers={"x-service-token": "wrong-secret-value"})
    assert response.status_code == 401
    assert response.json() == {  # the 401 body is the service's own and is unchanged
        "code": "unauthorized",
        "message": "A valid service token is required",
    }
    assert response.headers["x-request-id"]


def test_a_403_has_the_envelope_and_its_reference_is_the_request_id() -> None:
    client = TestClient(_app(), raise_server_exceptions=False)

    async def forgotten() -> dict[str, str]:
        return {}

    app = client.app
    app.add_api_route("/forgotten", forgotten, methods=["GET"])  # type: ignore[attr-defined]
    response = client.get("/forgotten", headers={**SECRET, "x-request-id": "req-abc-123"})
    assert response.status_code == 403
    body = response.json()
    assert body["detail"] == "Forbidden"
    assert body["error"]["code"] == "access_denied"
    assert body["error"]["reference"] == response.headers["x-request-id"] == "req-abc-123"


def test_every_real_route_is_declared_trusted_service_or_public() -> None:
    """Without the temporary demo, no real route is for a user: each is a trusted service's or
    open (health, readiness). A route added tomorrow must make the same choice, on purpose."""
    routes = _routes(_app())
    assert len(routes) >= 25
    for route in routes:
        declared = declaration_of(route.endpoint)
        assert declared is not None, f"{route.methods} {route.path} declares nothing"
        assert declared.kind in {"trusted_service", "public"}, (
            f"{route.methods} {route.path} is declared {declared.kind}"
        )


class _StubResolver:
    """Answers whatever caller it was given, to prove the interceptor's rules on the real routes."""

    def __init__(self, caller: Caller) -> None:
        self._caller = caller

    async def resolve(self, request: Request, *, trusted_only: bool) -> Caller:
        return self._caller


def _with_resolver(app: Any, caller: Caller) -> TestClient:
    (interceptor,) = [
        d.dependency for d in app.router.dependencies if isinstance(d.dependency, Interceptor)
    ]
    interceptor._resolver = _StubResolver(caller)
    return TestClient(app, raise_server_exceptions=False)


def test_a_trusted_service_route_refuses_a_user_caller() -> None:
    user = Caller(
        user_uid=uuid.uuid4(),
        user_type="internal",
        tenant_uids=frozenset(),
        session_uid=uuid.uuid4(),
        idp_user_id=None,
        trusted_service=False,
    )
    client = _with_resolver(_app(), user)
    # A signed-in user, however it got through the resolver, is not a trusted service.
    assert client.get("/users", headers=SECRET).status_code == 403


def test_a_user_route_refuses_a_trusted_service_caller() -> None:
    trusted = Caller(
        user_uid=None,
        user_type=None,
        tenant_uids=frozenset(),
        session_uid=None,
        idp_user_id=None,
        trusted_service=True,
    )
    app = _app(enable_guard_demo=True, service_token_public_keys={"k1": "unused"})
    client = _with_resolver(app, trusted)
    # The shared secret is no user's permission: the demo route is for a signed-in user.
    assert client.get("/demo/whoami", headers=SECRET).status_code == 403


def test_an_unknown_path_is_404_even_with_the_service_secret() -> None:
    """The interceptor runs for matched routes only: an unknown path never reaches the store."""
    client = TestClient(_app(), raise_server_exceptions=False)
    assert client.get("/no-such-route", headers=SECRET).status_code == 404


TRUSTED_ROUTES = [
    ("GET", "/users"),
    ("POST", "/users"),
    ("GET", "/auth-groups"),
    ("GET", "/auth-permissions"),
    ("GET", "/user-groups"),
    ("POST", "/user-groups"),
]


@pytest.mark.parametrize(("method", "path"), TRUSTED_ROUTES)
@pytest.mark.parametrize("unset", [None, ""])
@pytest.mark.parametrize(
    "headers", [{}, SECRET, {"x-service-token": ""}], ids=["none", "secret", "empty"]
)
def test_trusted_route_with_no_service_token_configured_is_refused(
    method: str,
    path: str,
    unset: str | None,
    headers: dict[str, str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A service whose token is unset must refuse every trusted call, never open it."""
    app = _app()
    app.state.service_token = unset  # what a hand-built, unprotected configuration would leave
    client = TestClient(app, raise_server_exceptions=False)
    with caplog.at_level("WARNING", logger="user_service"), capture_logs() as logs:
        response = client.request(
            method, path, headers=headers, json={} if method == "POST" else None
        )
    assert response.status_code == 401
    assert response.json() == {
        "code": "unauthorized",
        "message": "A valid service token is required",
    }
    # The misconfiguration itself is one error line (deps.py); the refusal is ONE structured line.
    assert "service_token_unconfigured route=" in caplog.text
    [denied] = [e for e in logs if e["event"] == "access_denied"]
    assert denied["reason"] == "service_token_unconfigured"
    assert TOKEN not in caplog.text and TOKEN not in repr(logs)


def test_health_and_ready_stay_open_with_no_service_token_configured() -> None:
    app = _app()
    app.state.service_token = None
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/ready").status_code in (200, 503)
