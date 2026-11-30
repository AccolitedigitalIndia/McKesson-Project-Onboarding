"""Shared fixtures. Tests never reach the real user-service, Okta, or Key Vault."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from app.config import Settings, get_settings

SERVICE_ROOT = Path(__file__).resolve().parent.parent

SettingsFactory = Callable[..., Settings]


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    """Never let a developer's .env / environment leak into a test."""
    for name in (
        "OKTA_ORG_URL",
        "OKTA_API_TOKEN",
        "INTERNAL_API_KEY",
        "USER_SERVICE_URL",
        # create_app() exports these for onboard_logging; don't let one test leak into the next.
        "SERVICE_NAME",
        "ENVIRONMENT",
        "APP_VERSION",
        "LOG_FORMAT",
        "LOG_LEVEL",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(
        "app.config.load_okta_secrets",
        lambda: {"okta_org_url": "https://okta.test", "okta_api_token": "test-token"},
    )
    # Tests are stdout-only: never append to the repo's logs/onboard_logs.txt (ADR-0005).
    monkeypatch.setenv("LOG_TO_FILE", "false")
    # The demo terminal print also appends to a file; tests must never write the real one.
    monkeypatch.setattr("app.demo_print.DEMO_FILE", tmp_path / "okta-demo-calls.txt")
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
            "environment": "local",  # the default is production; a laptop sets local explicitly
        }
        values.update(overrides)
        return Settings(_env_file=None, **values)  # type: ignore[arg-type]

    return factory
