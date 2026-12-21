"""Deny by default: every route declares who may call it; no API key means no access."""

from __future__ import annotations

import io
import logging
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest
from app.config import Settings
from app.main import create_app
from authz_core import AuthzConfigError, assert_routes_declared, declaration_of
from authz_core.audit import _entries
from fastapi.testclient import TestClient
from mckesson_logging import clear_request_context
from pydantic import ValidationError
from testing.helpers import SettingsFactory, parse_log_lines

from tests.test_invitations import FakeUserService, okta_ok

KEY = "k3y-" + "x" * 24
BODY = {"email": "a@example.com", "tenant_uid": "00000000-0000-0000-0000-000000000002"}
Logged = tuple[httpx.Response, list[dict[str, Any]], str]


@pytest.fixture(autouse=True)
def _clean_context() -> Iterator[None]:
    clear_request_context()
    yield
    clear_request_context()


def _app(make_settings: SettingsFactory, **overrides: object) -> Any:
    ready = httpx.MockTransport(lambda _: httpx.Response(200, json={"status": "ready"}))
    # Production without a key is refused at start-up (tested below). Here the start-up check is
    # bypassed, because the interceptor is the second line of defence and is tested on its own.
    environment = overrides.pop("environment", None)
    settings = make_settings(**overrides)
    if environment is not None:
        settings = settings.model_copy(update={"environment": environment})
    return create_app(settings, user_service_transport=ready)


def _working_app(make_settings: SettingsFactory, **overrides: object) -> Any:
    return create_app(
        make_settings(**overrides),
        okta_transport=httpx.MockTransport(okta_ok()),
        user_service_transport=httpx.MockTransport(FakeUserService()),
    )


def _logged(send: Callable[[], httpx.Response]) -> Logged:
    buffer = io.StringIO()
    root = logging.getLogger()
    handler = logging.StreamHandler(buffer)
    handler.setFormatter(root.handlers[0].formatter)
    root.addHandler(handler)
    try:
        response = send()
    finally:
        root.removeHandler(handler)
    lines = parse_log_lines(buffer)
    return response, lines, buffer.getvalue()


def test_no_key_configured_refuses_in_production(make_settings: SettingsFactory) -> None:
    app = _app(make_settings, environment="production")  # no key; start-up check bypassed
    with TestClient(app) as client:
        for headers in ({}, {"X-API-Key": ""}, {"X-API-Key": "anything"}):
            response = client.post("/invitationService", json=BODY, headers=headers)
            assert response.status_code == 401
        assert client.get("/health").status_code == 200  # public stays open


@pytest.mark.parametrize("environment", ["development", "dev", "staging", "production", ""])
def test_no_key_configured_refuses_outside_local(
    make_settings: SettingsFactory, environment: str
) -> None:
    with TestClient(_app(make_settings, environment=environment)) as client:
        assert client.post("/invitationService", json=BODY).status_code == 401


def test_no_key_configured_is_open_only_for_an_explicit_local_run(
    make_settings: SettingsFactory,
) -> None:
    # The behaviour kept for a developer laptop: environment `local`, no key.
    with TestClient(_working_app(make_settings, environment="local")) as client:
        assert client.post("/invitationService", json=BODY).status_code == 202


def test_an_empty_key_counts_as_no_key(make_settings: SettingsFactory) -> None:
    app = _app(make_settings, environment="production", internal_api_key="")
    with TestClient(app) as client:
        response = client.post("/invitationService", json=BODY, headers={"X-API-Key": ""})
    assert response.status_code == 401


def test_the_unconfigured_refusal_is_logged_as_an_error(make_settings: SettingsFactory) -> None:
    app = _app(make_settings, environment="production", log_format="json")
    with TestClient(app) as client:
        _, lines, _ = _logged(lambda: client.post("/invitationService", json=BODY))
    assert [x["level"] for x in lines if x["event"] == "api_key_unconfigured"] == ["error"]
    denied = [x for x in lines if x["event"] == "access_denied"]
    assert [d["reason"] for d in denied] == ["api_key_unconfigured"]
    assert denied[0]["route"] == "/invitationService" and denied[0]["method"] == "POST"
    # a misconfiguration, not a caller refused: error + failure
    assert denied[0]["level"] == "error"
    assert denied[0]["outcome"] == "failure" and denied[0]["category"] == "security"


def test_wrong_key_401(make_settings: SettingsFactory) -> None:
    with TestClient(_app(make_settings, internal_api_key=KEY)) as client:
        response = client.post("/invitationService", json=BODY, headers={"X-API-Key": "no"})
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid or missing API key"


def test_right_key_200(make_settings: SettingsFactory) -> None:
    with TestClient(_working_app(make_settings, internal_api_key=KEY)) as client:
        response = client.post("/invitationService", json=BODY, headers={"X-API-Key": KEY})
    assert response.status_code == 202  # the invitation was created: the key opened the route


@pytest.mark.parametrize(
    "form", ["missing", "wrong", "empty", "query_string", "bearer", "prefix", "padded"]
)
def test_every_wrong_form_of_the_key_is_401(make_settings: SettingsFactory, form: str) -> None:
    url = "/invitationService"
    headers: dict[str, str] = {}
    if form == "wrong":
        headers = {"X-API-Key": "nope"}
    elif form == "empty":
        headers = {"X-API-Key": ""}
    elif form == "query_string":
        url = f"/invitationService?x-api-key={KEY}&api_key={KEY}"
    elif form == "bearer":
        headers = {"Authorization": f"Bearer {KEY}"}
    elif form == "prefix":
        headers = {"X-API-Key": KEY[:-1]}
    elif form == "padded":
        headers = {"X-API-Key": KEY + " "}
    with TestClient(_app(make_settings, internal_api_key=KEY)) as client:
        response = client.post(url, json=BODY, headers=headers)
    assert response.status_code == 401
    assert response.json()["detail"] == "Invalid or missing API key"


def test_each_refusal_logs_one_access_denied_with_its_reason_and_never_the_key(
    make_settings: SettingsFactory,
) -> None:
    sent = "wrong-" + "y" * 20
    with TestClient(_app(make_settings, internal_api_key=KEY, log_format="json")) as client:
        _, missing, raw1 = _logged(lambda: client.post("/invitationService", json=BODY))
        _, wrong, raw2 = _logged(
            lambda: client.post("/invitationService", json=BODY, headers={"X-API-Key": sent})
        )
    assert [x["reason"] for x in missing if x["event"] == "access_denied"] == ["missing_api_key"]
    assert [x["reason"] for x in wrong if x["event"] == "access_denied"] == ["invalid_api_key"]
    for line in (*missing, *wrong):
        if line["event"] == "access_denied":  # a known caller refused: info + denied
            assert line["level"] == "info" and line["outcome"] == "denied"
    for raw in (raw1, raw2):
        assert KEY not in raw and sent not in raw


def test_health_and_liveness_stay_open_without_a_key(make_settings: SettingsFactory) -> None:
    with TestClient(_app(make_settings, internal_api_key=KEY)) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/livez").status_code == 200


def test_a_trusted_route_needs_no_user(make_settings: SettingsFactory) -> None:
    # The key alone is enough: no cookie, no token, no user header.
    with TestClient(_working_app(make_settings, internal_api_key=KEY)) as client:
        response = client.post("/invitationService", json=BODY, headers={"X-API-Key": KEY})
    assert response.status_code == 202


def test_every_route_is_declared(make_settings: SettingsFactory) -> None:
    app = _app(make_settings, internal_api_key=KEY)
    kinds: dict[str, str] = {}
    for entry in _entries(app.routes):
        assert entry.api is not None, entry.path
        declaration = declaration_of(entry.api.endpoint)
        assert declaration is not None, f"{entry.path} declares nothing"
        kinds[entry.path] = declaration.kind
    assert kinds == {
        "/health": "public",
        "/livez": "public",
        "/invitationService": "trusted_service",
        "/invitationService/resend": "trusted_service",
        "/invitationService/recovery-state": "trusted_service",
        "/invitationService/reset-factors": "trusted_service",
    }
    assert_routes_declared(app)


def test_a_route_added_without_a_declaration_is_refused(make_settings: SettingsFactory) -> None:
    app = _app(make_settings, internal_api_key=KEY)

    async def forgotten() -> dict[str, str]:
        return {"ok": "never"}

    app.add_api_route("/forgotten", forgotten, methods=["GET"])
    with pytest.raises(AuthzConfigError):
        assert_routes_declared(app)
    client = TestClient(app, raise_server_exceptions=False)
    assert client.get("/forgotten", headers={"X-API-Key": KEY}).status_code == 403


def test_a_403_has_the_envelope_and_its_reference_is_the_request_id(
    make_settings: SettingsFactory,
) -> None:
    app = _app(make_settings, internal_api_key=KEY)

    async def forgotten() -> dict[str, str]:
        return {"ok": "never"}

    app.add_api_route("/forgotten", forgotten, methods=["GET"])
    client = TestClient(app, raise_server_exceptions=False)
    response = client.get("/forgotten", headers={"X-API-Key": KEY, "x-request-id": "req-abc-123"})
    assert response.status_code == 403
    body = response.json()
    assert body["detail"] == "Forbidden"  # as before
    assert body["error"]["code"] == "access_denied"
    assert body["error"]["reference"] == response.headers["x-request-id"] == "req-abc-123"


def test_a_401_carries_a_request_id_and_keeps_its_body(make_settings: SettingsFactory) -> None:
    with TestClient(_app(make_settings, internal_api_key=KEY)) as client:
        response = client.post("/invitationService", json=BODY, headers={"X-API-Key": "no"})
    assert response.status_code == 401
    assert response.json() == {"detail": "Invalid or missing API key"}  # no envelope on a 401
    assert response.headers["x-request-id"]


def test_the_docs_routes_are_off_by_default(make_settings: SettingsFactory) -> None:
    with TestClient(_app(make_settings, internal_api_key=KEY)) as client:
        assert client.get("/docs").status_code == 404
        assert client.get("/openapi.json").status_code == 404


def test_start_up_refuses_outside_local_without_a_key(make_settings: SettingsFactory) -> None:
    with pytest.raises(ValidationError, match="INTERNAL_API_KEY"):
        make_settings(environment="production")
    with pytest.raises(ValidationError, match="INTERNAL_API_KEY"):
        make_settings(environment="staging")
    assert make_settings(environment="production", internal_api_key="k")


def test_default_settings_are_not_keyless_open() -> None:
    # A deployment that sets neither ENVIRONMENT nor INTERNAL_API_KEY must not run open.
    with pytest.raises(ValidationError, match="INTERNAL_API_KEY"):
        Settings(
            _env_file=None,
            okta_org_url="https://okta.test",
            okta_client_id="0oa1",
            okta_private_key="PEM",
        )
    unvalidated = Settings.model_construct(okta_org_url="https://okta.test")
    assert unvalidated.environment == "production"
    assert unvalidated.api_key_open is False


@pytest.mark.parametrize("key", ["", " ", "   	"])
@pytest.mark.parametrize("environment", ["production", "staging", "dev", "development", ""])
def test_start_up_refuses_an_empty_or_blank_key_outside_local(
    make_settings: SettingsFactory, environment: str, key: str
) -> None:
    with pytest.raises(ValidationError, match="INTERNAL_API_KEY"):
        make_settings(environment=environment, internal_api_key=key)


@pytest.mark.parametrize("environment", ["dev", "development"])
def test_start_up_refuses_dev_and_development_without_a_key(
    make_settings: SettingsFactory, environment: str
) -> None:
    with pytest.raises(ValidationError, match="INTERNAL_API_KEY"):
        make_settings(environment=environment)


def test_local_with_an_empty_key_is_open_and_normalised(make_settings: SettingsFactory) -> None:
    for environment in ("local", " LOCAL "):
        assert make_settings(environment=environment, internal_api_key=" ").api_key_open is True
    assert make_settings(environment="local", internal_api_key=KEY).api_key_open is False
