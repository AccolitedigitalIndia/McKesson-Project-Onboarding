"""Shared fixtures. Unit tests never touch a real database or the real Okta."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from app.config import Settings, get_settings

SERVICE_ROOT = Path(__file__).resolve().parent.parent

# Port 1 on loopback: connection refused immediately.
UNREACHABLE_DATABASE_URL = "postgresql://nobody:nothing@127.0.0.1:1/unreachable"

SettingsFactory = Callable[..., Settings]


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Never let a developer's .env / environment leak into a test."""
    for name in ("DATABASE_URL", "OKTA_ORG_URL", "OKTA_API_TOKEN", "INTERNAL_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(
        "app.config.load_okta_secrets",
        lambda: {"okta_org_url": "https://okta.test", "okta_api_token": "test-token"},
    )
    monkeypatch.chdir(SERVICE_ROOT)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def make_settings() -> SettingsFactory:
    def factory(database_url: str, **overrides: object) -> Settings:
        values: dict[str, object] = {
            "database_url": database_url,
            "okta_org_url": "https://okta.test",
            "okta_api_token": "test-token",
            "log_format": "pretty",
            "db_connect_timeout_seconds": 2.0,
        }
        values.update(overrides)
        return Settings(_env_file=None, **values)  # type: ignore[arg-type]

    return factory


@pytest.fixture
def unreachable_settings(make_settings: SettingsFactory) -> Settings:
    return make_settings(UNREACHABLE_DATABASE_URL)
