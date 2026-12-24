"""Shared fixtures. Tests never reach a real ClamAV."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from app.config import Settings, get_settings
from testing.helpers import TEST_KEY, SettingsFactory


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Never let a developer's .env / environment leak into a test."""
    for name in (
        "INTERNAL_API_KEY",
        "CLAMD_HOST",
        "CLAMD_PORT",
        "MAX_SCAN_BYTES",
        "SERVICE_NAME",
        "ENVIRONMENT",
        "APP_VERSION",
        "LOG_FORMAT",
        "LOG_LEVEL",
    ):
        monkeypatch.delenv(name, raising=False)
    # Tests are stdout-only: never append to the repo's logs/onboard_logs.txt (ADR-0005).
    monkeypatch.setenv("LOG_TO_FILE", "false")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def make_settings() -> SettingsFactory:
    def factory(**overrides: object) -> Settings:
        values: dict[str, object] = {
            "environment": "local",
            "log_format": "pretty",
            "internal_api_key": TEST_KEY,
        }
        values.update(overrides)
        return Settings(_env_file=None, **values)  # type: ignore[arg-type]

    return factory
