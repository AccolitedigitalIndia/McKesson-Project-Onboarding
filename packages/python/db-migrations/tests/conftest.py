"""Fixtures for the migration tests.

The unit tests (tests/unit) need nothing. The integration tests (tests/integration)
need a real PostgreSQL 16 database: set TEST_DATABASE_URL to a THROWAWAY database, because
the tests wipe it (the public and onboard schemas) and rebuild it with `alembic upgrade head`.
Without TEST_DATABASE_URL the integration tests are skipped.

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

from tests.helpers import alembic, async_url, ensure_database, wipe_database


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Everything under tests/integration needs a database; the unit tests never do."""
    has_database = bool(os.getenv("MIGRATION_TEST_DATABASE_URL") or os.getenv("TEST_DATABASE_URL"))
    skip = pytest.mark.skip(reason="MIGRATION_TEST_DATABASE_URL / TEST_DATABASE_URL not set")
    for item in items:
        if "integration" in item.path.parts:
            item.add_marker(pytest.mark.integration)
            if not has_database:
                item.add_marker(skip)


@pytest.fixture(scope="session")
def migrated_database() -> None:
    """Rebuild the database once per run, with the real migrations.

    Not autouse: only a test that needs the database asks for it (through `engine`, `conn` or
    directly), so a unit-only run never touches any database.
    """
    asyncio.run(ensure_database())  # a worker's own database (pytest-xdist) is made on first use
    asyncio.run(wipe_database())  # refuses anything that is not clearly a throwaway database
    alembic("upgrade", "head")


@pytest_asyncio.fixture
async def engine(migrated_database: None) -> AsyncIterator[AsyncEngine]:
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
