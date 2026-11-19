"""Fixtures for the migration tests.

Everything here needs a real PostgreSQL 16 database. Set TEST_DATABASE_URL to a
THROWAWAY database: the tests wipe it (the public and onboard schemas) and
rebuild it with `alembic upgrade head`. Without TEST_DATABASE_URL every test is
skipped.

    docker run -d --name migrations-test-db -e POSTGRES_PASSWORD=postgres \\
        -e POSTGRES_DB=migrations_test -p 5441:5432 postgres:16
    TEST_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:5441/migrations_test pytest
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from tests.helpers import alembic, async_url, wipe_database


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if os.getenv("TEST_DATABASE_URL"):
        return
    skip = pytest.mark.skip(reason="TEST_DATABASE_URL not set")
    for item in items:
        item.add_marker(skip)


@pytest.fixture(scope="session", autouse=True)
def _migrated_database() -> None:
    """Rebuild the database once per run, with the real migrations."""
    if not os.getenv("TEST_DATABASE_URL"):
        return
    asyncio.run(wipe_database())
    alembic("upgrade", "head")


@pytest_asyncio.fixture
async def engine() -> AsyncIterator[AsyncEngine]:
    eng = create_async_engine(async_url())
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture
async def conn(engine: AsyncEngine) -> AsyncIterator[AsyncConnection]:
    """One connection per test, inside a transaction that is rolled back."""
    async with engine.connect() as c:
        trans = await c.begin()
        yield c
        await trans.rollback()
