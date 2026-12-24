"""The throwaway database for the integration tests (itests/). Unit tests (tests/) need none."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import pytest_asyncio
from mckesson_db import normalize_url
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Tests that need a database are marked ``integration``; they skip without one.

    A job that provides a database should set REQUIRE_INTEGRATION, so a missing TEST_DATABASE_URL
    fails the build instead of skipping.
    """
    has_database = bool(os.environ.get("TEST_DATABASE_URL"))
    if os.environ.get("REQUIRE_INTEGRATION") and not has_database:
        pytest.exit("REQUIRE_INTEGRATION is set but TEST_DATABASE_URL is not", returncode=2)
    skip = pytest.mark.skip(reason="TEST_DATABASE_URL is not set")
    for item in items:
        if item.get_closest_marker("integration") and not has_database:
            item.add_marker(skip)


MIGRATIONS = Path(__file__).resolve().parents[1] / "mckesson-onboard-db"


@pytest.fixture(scope="session")
def database_url() -> str:
    url = os.environ["TEST_DATABASE_URL"]
    if "test" not in urlsplit(url).path.lower():
        pytest.exit("TEST_DATABASE_URL must point at a database whose name contains 'test'")
    return url


@pytest_asyncio.fixture(scope="session")
async def engine(database_url: str) -> AsyncIterator[AsyncEngine]:
    eng = create_async_engine(normalize_url(database_url))
    async with eng.begin() as c:
        # the workflow schemas (migration WFE_0001) reference onboard, so they go first
        await c.execute(text("DROP SCHEMA IF EXISTS audit CASCADE"))
        await c.execute(text("DROP SCHEMA IF EXISTS runtime CASCADE"))
        await c.execute(text("DROP SCHEMA IF EXISTS config CASCADE"))
        await c.execute(text("DROP SCHEMA IF EXISTS onboard CASCADE"))
        await c.execute(text("DROP SCHEMA public CASCADE"))
        await c.execute(text("CREATE SCHEMA public"))
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic.ini", "upgrade", "head"],
        cwd=MIGRATIONS,
        env={**os.environ, "DATABASE_URL": database_url},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture
async def factory(engine: AsyncEngine) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    """Sessions that really commit (a job opens its own), so the job tables are emptied first."""
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM onboard.inactive_user_report_item"))
        await conn.execute(text("DELETE FROM onboard.job_run"))
        await conn.execute(
            text("DELETE FROM onboard.user_tenant WHERE user_uid <> :system"),
            {"system": "ffffffff-ffff-ffff-ffff-ffffffffffff"},
        )
        await conn.execute(
            text('DELETE FROM onboard."user" WHERE uid <> :system'),
            {"system": "ffffffff-ffff-ffff-ffff-ffffffffffff"},
        )
    yield async_sessionmaker(engine, expire_on_commit=False)
