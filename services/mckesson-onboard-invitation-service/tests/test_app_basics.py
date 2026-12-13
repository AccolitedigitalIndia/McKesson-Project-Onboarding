"""Config validation, health, and the API-key guard."""

from __future__ import annotations

import httpx
import pytest
from app import __version__
from app.config import Settings
from app.main import create_app
from fastapi.testclient import TestClient
from pydantic import ValidationError
from testing.helpers import SettingsFactory


def test_okta_url_must_be_https() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, okta_org_url="http://insecure.example", okta_api_token="t")


def test_health_503_when_the_user_service_is_unreachable(make_settings: SettingsFactory) -> None:
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    app = create_app(make_settings(), user_service_transport=httpx.MockTransport(down))
    with TestClient(app) as client:
        response = client.get("/health")
        assert client.get("/livez").json() == {"status": "ok", "version": __version__}
    assert response.status_code == 503
    assert response.json()["user_service"] == "unreachable"
    assert "user-service.test" not in response.text


def test_health_ok_when_the_user_service_answers(make_settings: SettingsFactory) -> None:
    ready = httpx.MockTransport(lambda _: httpx.Response(200, json={"status": "ready"}))
    with TestClient(create_app(make_settings(), user_service_transport=ready)) as client:
        assert client.get("/health").json()["user_service"] == "ok"


def test_api_key_required_when_configured(make_settings: SettingsFactory) -> None:
    with TestClient(create_app(make_settings(internal_api_key="s3cret"))) as client:
        missing = client.post("/invitationService", json={"email": "a@b.com"})
        wrong = client.post(
            "/invitationService", json={"email": "a@b.com"}, headers={"X-API-Key": "no"}
        )
    assert missing.status_code == 401
    assert wrong.status_code == 401


# Outside local environments the service must use the OAuth service app, not a static token.
SERVICE_APP = {"okta_api_token": None, "okta_client_id": "0oa1", "okta_private_key": "PEM"}


def test_api_key_is_required_outside_local_environments(make_settings: SettingsFactory) -> None:
    with pytest.raises(ValidationError, match="INTERNAL_API_KEY"):
        make_settings(environment="production", **SERVICE_APP)
    assert make_settings(environment="production", internal_api_key="k", **SERVICE_APP)
    assert make_settings(environment="local")  # only an explicit local run may be open
    with pytest.raises(ValidationError, match="INTERNAL_API_KEY"):
        make_settings(environment="dev")  # was allowed before: dev may be a deployed environment
