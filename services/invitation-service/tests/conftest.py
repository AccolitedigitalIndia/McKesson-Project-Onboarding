"""Shared fixtures.

Unit tests never touch a real database. Integration tests (tests/integration)
run against the PostgreSQL database named by TEST_DATABASE_URL and are skipped
when it is unset. That database is WIPED (downgraded to base) — never point it
at anything but a throwaway database.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from app.config import Settings, get_settings

SERVICE_ROOT = Path(__file__).resolve().parent.parent

# Port 1 on loopback: connection refused immediately — a real "Postgres is
# down" condition without waiting on a timeout.
UNREACHABLE_DATABASE_URL = "postgresql://nobody:nothing@127.0.0.1:1/unreachable"

SettingsFactory = Callable[[str], Settings]


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Never let a developer's .env / DATABASE_URL leak into a test."""
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.chdir(SERVICE_ROOT)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def make_settings() -> SettingsFactory:
    def factory(database_url: str) -> Settings:
        return Settings(
            _env_file=None,
            database_url=database_url,
            log_format="pretty",
            db_connect_timeout_seconds=2.0,
        )

    return factory


@pytest.fixture
def unreachable_settings(make_settings: SettingsFactory) -> Settings:
    return make_settings(UNREACHABLE_DATABASE_URL)
