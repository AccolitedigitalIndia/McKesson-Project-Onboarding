"""The system (dev) actor: allowed only with ENVIRONMENT=local (``dev`` is a deployed environment
and the BFF always names the person there), never on approve or publish, and the settings that read
from the environment fail with a clear message."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.db import get_session
from app.main import create_app

BFF_KEY = "b" * 24
VERSION = uuid.uuid4()


class Allowed:
    async def permission_codes(self, user_uid: Any) -> frozenset[str]:
        return frozenset({"configurator.access"})


def _env(monkeypatch: pytest.MonkeyPatch, **extra: str) -> None:
    for name in ("ENVIRONMENT", "CONFIGURATOR_ALLOW_DEV_ACTOR", "USER_SERVICE_TIMEOUT_SECONDS"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://x@localhost:1/none")
    monkeypatch.setenv("CONFIGURATOR_SERVICE_TOKENS", f'{{"bff-internal": "{BFF_KEY}"}}')
    monkeypatch.setenv("USER_SERVICE_URL", "http://users.test")
    monkeypatch.setenv("USER_SERVICE_TOKEN", "u" * 24)
    for name, value in extra.items():
        monkeypatch.setenv(name, value)


@pytest.mark.parametrize("environment", ["dev", "qa", "production", "prod", "", "staging"])
def test_the_dev_actor_is_refused_at_start_up_outside_local(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    # dev is a deployed environment: with the flag on there, any holder of the BFF key could read
    # and edit the definition with no permission check
    _env(monkeypatch, ENVIRONMENT=environment, CONFIGURATOR_ALLOW_DEV_ACTOR="true")
    with pytest.raises(RuntimeError, match="CONFIGURATOR_ALLOW_DEV_ACTOR"):
        get_settings()


def test_the_dev_actor_is_allowed_only_in_local(monkeypatch: pytest.MonkeyPatch) -> None:
    _env(monkeypatch, ENVIRONMENT="local", CONFIGURATOR_ALLOW_DEV_ACTOR="true")
    assert get_settings().allow_dev_actor is True


def test_without_the_flag_deployed_environments_start(monkeypatch: pytest.MonkeyPatch) -> None:
    for environment in ("dev", "qa", "production"):
        _env(monkeypatch, ENVIRONMENT=environment)
        assert get_settings().allow_dev_actor is False


@pytest.mark.parametrize("value", ["soon", "0", "-1", "nan", "inf"])
def test_a_bad_user_service_timeout_is_a_clear_start_up_error(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    _env(monkeypatch, USER_SERVICE_TIMEOUT_SECONDS=value)
    with pytest.raises(RuntimeError, match="USER_SERVICE_TIMEOUT_SECONDS"):
        get_settings()


def test_the_user_service_timeout_is_read(monkeypatch: pytest.MonkeyPatch) -> None:
    _env(monkeypatch, USER_SERVICE_TIMEOUT_SECONDS="2.5")
    assert get_settings().user_service_timeout_seconds == 2.5


def _client(**settings: bool) -> TestClient:
    app = create_app(
        Settings(
            database_url="postgresql://x@localhost:1/none",
            service_tokens={"bff-internal": BFF_KEY, "workflow-runner": "r" * 24},
            **settings,
        ),
        identity=Allowed(),
    )

    async def no_database() -> Any:
        yield object()  # approve and publish are refused before any query

    app.dependency_overrides[get_session] = no_database
    return TestClient(app, raise_server_exceptions=False)


@pytest.mark.parametrize("action", ["approve", "publish"])
def test_the_system_actor_never_approves_or_publishes(action: str) -> None:
    with _client(allow_dev_actor=True) as client:
        response = client.post(
            f"/configurator/versions/{VERSION}/{action}", headers={"x-service-token": BFF_KEY}
        )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "person_required"


@pytest.mark.parametrize("action", ["approve", "publish"])
def test_no_actor_with_the_flag_off_is_a_400(action: str) -> None:
    with _client() as client:
        response = client.post(
            f"/configurator/versions/{VERSION}/{action}", headers={"x-service-token": BFF_KEY}
        )
    assert response.status_code == 400
