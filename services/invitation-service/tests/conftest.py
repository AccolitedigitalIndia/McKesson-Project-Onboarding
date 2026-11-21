"""Shared fixtures. Tests never reach the real user-service, Okta, or Key Vault."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from app.config import Settings, get_settings

SERVICE_ROOT = Path(__file__).resolve().parent.parent

SettingsFactory = Callable[..., Settings]


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Never let a developer's .env / environment leak into a test."""
    for name in ("OKTA_ORG_URL", "OKTA_API_TOKEN", "INTERNAL_API_KEY", "USER_SERVICE_URL"):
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
    def factory(**overrides: object) -> Settings:
        values: dict[str, object] = {
            "okta_org_url": "https://okta.test",
            "okta_api_token": "test-token",
            "user_service_url": "http://user-service.test",
            "log_format": "pretty",
        }
        values.update(overrides)
        return Settings(_env_file=None, **values)  # type: ignore[arg-type]

    return factory
