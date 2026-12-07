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
        lambda method: {"okta_org_url": "https://okta.test", "okta_api_token": "test-token"},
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
            "environment": "local",  # the default is production, which is strict
            "user_service_url": "http://user-service.test",
            "log_format": "pretty",
        }
        values.update(overrides)
        # A static SSWS token is only accepted in local/dev: a deployed-style environment gets the
        # OAuth service app unless the test sets its own credentials.
        environment = str(values["environment"]).strip().lower()
        has_own_credentials = {"okta_client_id", "okta_private_key"} & overrides.keys()
        if environment not in {"local", "dev", "development"} and not has_own_credentials:
            values.update(okta_api_token=None, okta_client_id="0oa1", okta_private_key="PEM")
        return Settings(_env_file=None, **values)  # type: ignore[arg-type]

    return factory
