"""Fixtures for the database sign-in backend tests: skip without a database, and an engine."""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import pytest_asyncio
from login_engine import dispose_engine, get_engine
from login_support import (  # noqa: F401  (pytest fixtures shared by the test modules)
    backend,
    db,
    migrate_with_password_table,
    migrated,
    okta,
    rsa_key,
    signing,
)
from sqlalchemy import text

MIGRATIONS = Path(__file__).resolve().parents[1] / "mckesson-onboard-db"
ISSUER = "https://idp.example/oauth2/default"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Fail the run, not skip, when CI requires the integration tests but has no database."""
    if os.environ.get("REQUIRE_INTEGRATION") and not os.environ.get("TEST_DATABASE_URL"):
        pytest.exit("REQUIRE_INTEGRATION is set but TEST_DATABASE_URL is not", returncode=2)


@pytest_asyncio.fixture
async def pg(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    """A migrated throwaway database with no users in it."""
    url = os.environ["TEST_DATABASE_URL"]
    if "test" not in urlsplit(url).path.lower():
        pytest.exit("TEST_DATABASE_URL must name a database containing 'test'")
    migrate_with_password_table(url)
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("OIDC_ISSUER", ISSUER)
    await dispose_engine()
    async with get_engine().begin() as conn:
        await conn.execute(text("DELETE FROM config.onboarding_settings"))  # seeded by OSET_0001
        await conn.execute(
            text(
                "DELETE FROM config.config_parameter "
                "WHERE param_key = 'onboarding_settings_freeze_from'"
            )
        )
        await conn.execute(  # seeded by CLOCK_0001, authored by the system user
            text("DELETE FROM config.sla_milestone WHERE milestone_key LIKE 'step1\\_%'")
        )
        await conn.execute(text("DELETE FROM config.sla_clock WHERE clock_key = 'step1_time'"))
        await conn.execute(text('DELETE FROM onboard."user"'))
    yield
    async with get_engine().begin() as conn:
        await conn.execute(text("DELETE FROM config.onboarding_settings"))  # seeded by OSET_0001
        await conn.execute(
            text(
                "DELETE FROM config.config_parameter "
                "WHERE param_key = 'onboarding_settings_freeze_from'"
            )
        )
        await conn.execute(  # seeded by CLOCK_0001, authored by the system user
            text("DELETE FROM config.sla_milestone WHERE milestone_key LIKE 'step1\\_%'")
        )
        await conn.execute(text("DELETE FROM config.sla_clock WHERE clock_key = 'step1_time'"))
        await conn.execute(text('DELETE FROM onboard."user"'))
    await dispose_engine()


@pytest.fixture(autouse=True)
def _fresh_rate_limits() -> None:
    """Every test starts with an empty request-limit table (the counts live in the process)."""
    from session_login import rate_limit

    rate_limit.reset()
