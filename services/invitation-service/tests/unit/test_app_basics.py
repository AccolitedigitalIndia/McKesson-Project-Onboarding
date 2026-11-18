"""Config validation, health without a database, and the API-key guard."""

from __future__ import annotations

import pytest
from app import __version__
from app.config import Settings
from app.main import create_app
from fastapi.testclient import TestClient
from pydantic import ValidationError

from tests.conftest import SettingsFactory


def test_okta_url_must_be_https() -> None:
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            database_url="postgresql://u:p@h/d",
            okta_org_url="http://insecure.example",
            okta_api_token="t",
        )


def test_okta_url_trailing_slash_is_stripped() -> None:
    s = Settings(
        _env_file=None,
        database_url="postgresql://u:p@h/d",
        okta_org_url="https://x.okta.com/",
        okta_api_token="t",
    )
    assert s.okta_org_url == "https://x.okta.com"


def test_secrets_are_not_in_repr(unreachable_settings: Settings) -> None:
    assert "test-token" not in repr(unreachable_settings)


def test_health_503_when_database_unreachable(unreachable_settings: Settings) -> None:
    with TestClient(create_app(unreachable_settings)) as client:
        response = client.get("/health")
        assert client.get("/livez").json() == {"status": "ok", "version": __version__}
    assert response.status_code == 503
    assert "127.0.0.1" not in response.text


def test_api_key_required_when_configured(make_settings: SettingsFactory) -> None:
    settings = make_settings("postgresql://u:p@127.0.0.1:1/d", internal_api_key="s3cret")
    with TestClient(create_app(settings)) as client:
        missing = client.post("/invitations", json={"email": "a@b.com"})
        wrong = client.post("/invitations", json={"email": "a@b.com"}, headers={"X-API-Key": "no"})
    assert missing.status_code == 401
    assert wrong.status_code == 401


def test_invalid_email_is_422(unreachable_settings: Settings) -> None:
    with TestClient(create_app(unreachable_settings)) as client:
        response = client.post("/invitations", json={"email": "not-an-email"})
    assert response.status_code == 422
