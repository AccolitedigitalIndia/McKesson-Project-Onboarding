"""DB_* settings reach the engine, and a bad value stops the start-up. No database needed."""

from __future__ import annotations

from typing import Any

import pytest
from app.db import engine as app_engine
from app.main import app
from fastapi.testclient import TestClient
from mckesson_db import DbSettingsError
from mckesson_db import engine as shared_engine

URL = "postgresql://u:p@localhost:5432/db"


@pytest.fixture(autouse=True)
def _no_ambient_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    """Start from a clean environment: nothing from the developer's shell leaks in."""
    for name in (
        "DATABASE_URL",
        "DB_POOL_SIZE",
        "DB_MAX_OVERFLOW",
        "DB_POOL_TIMEOUT_SECONDS",
        "DB_POOL_RECYCLE_SECONDS",
        "DB_CONNECT_TIMEOUT_SECONDS",
        "DB_STATEMENT_TIMEOUT_MS",
        "DB_IDLE_IN_TRANSACTION_TIMEOUT_MS",
        "DB_APPLICATION_NAME",
    ):
        monkeypatch.delenv(name, raising=False)
    # The app boots the staff Okta login too, which needs its settings. Give it fixed ones, with
    # every endpoint set so start-up makes no network call to discover them.
    for name, value in {
        "ENVIRONMENT": "local",
        "OKTA_ISSUER": "https://okta.test/oauth2/default",
        "OKTA_CLIENT_ID": "test-client",
        "OKTA_CLIENT_SECRET": "test-secret",
        "OKTA_REDIRECT_URI": "http://localhost:5174/auth/callback",
        "OKTA_AUTHORIZE_URL": "https://okta.test/authorize",
        "OKTA_TOKEN_URL": "https://okta.test/token",
        "OKTA_REVOKE_URL": "https://okta.test/revoke",
        "OKTA_JWKS_URL": "https://okta.test/keys",
    }.items():
        monkeypatch.setenv(name, value)


async def test_settings_from_the_environment_reach_the_engine(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}
    real = shared_engine._create_async_engine

    def spy(url: str, **kwargs: Any) -> Any:
        captured.update(kwargs)
        return real(url, **kwargs)

    monkeypatch.setattr(shared_engine, "_create_async_engine", spy)
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setenv("DB_POOL_SIZE", "7")
    monkeypatch.setenv("DB_MAX_OVERFLOW", "2")
    monkeypatch.setenv("DB_STATEMENT_TIMEOUT_MS", "1234")

    app_engine.get_sessionmaker()  # builds the engine; opens no connection
    try:
        assert captured["pool_size"] == 7
        assert captured["max_overflow"] == 2
        server = captured["connect_args"]["server_settings"]
        assert server["statement_timeout"] == "1234"
        assert server["application_name"] == "bff-internal"
    finally:
        await app_engine.dispose_engine()


async def test_defaults_apply_when_nothing_is_set(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}
    real = shared_engine._create_async_engine

    def spy(url: str, **kwargs: Any) -> Any:
        captured.update(kwargs)
        return real(url, **kwargs)

    monkeypatch.setattr(shared_engine, "_create_async_engine", spy)
    monkeypatch.setenv("DATABASE_URL", URL)

    app_engine.get_sessionmaker()
    try:
        assert captured["pool_size"] == 5
        server = captured["connect_args"]["server_settings"]
        assert server["statement_timeout"] == "30000"
        assert server["idle_in_transaction_session_timeout"] == "60000"
    finally:
        await app_engine.dispose_engine()


async def test_the_engine_uses_the_settings_validated_at_start_up(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}
    real = shared_engine._create_async_engine

    def spy(url: str, **kwargs: Any) -> Any:
        captured.update(kwargs)
        return real(url, **kwargs)

    monkeypatch.setattr(shared_engine, "_create_async_engine", spy)
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setenv("DB_POOL_SIZE", "3")
    app_engine.check_db_configuration()
    monkeypatch.setenv("DB_POOL_SIZE", "not-a-number")  # changes after the check

    app_engine.get_sessionmaker()
    try:
        assert captured["pool_size"] == 3
    finally:
        await app_engine.dispose_engine()


def test_a_bad_value_stops_the_start_up(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setenv("DB_POOL_SIZE", "many")
    with pytest.raises(DbSettingsError, match="DB_POOL_SIZE"), TestClient(app):
        pass


def test_a_url_the_driver_cannot_use_stops_the_start_up(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", URL + "?sslrootcert=/ca.pem")  # libpq-only parameter
    with pytest.raises(ValueError, match="sslrootcert"), TestClient(app):
        pass


def test_valid_settings_start_up_normally(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", URL)
    monkeypatch.setenv("DB_POOL_SIZE", "3")
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200


def test_no_database_configured_still_starts() -> None:
    with TestClient(app) as client:
        assert client.get("/health").status_code == 200
