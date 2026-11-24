"""Fixtures: a real PostgreSQL database built by the shared migrations.

Set TEST_DATABASE_URL to a THROWAWAY database: the tests wipe it (the public and onboard
schemas) and rebuild it with packages/python/db-migrations. Without it the database tests
are skipped.

    docker run -d --name bff-internal-test-db -e POSTGRES_PASSWORD=postgres \\
        -e POSTGRES_DB=bff_internal_test -p 5442:5432 postgres:16
    TEST_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:5442/bff_internal_test pytest
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from app.deps import get_session
from app.main import app
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from tests.seed import seed_permission_matrix

MIGRATIONS = Path(__file__).resolve().parents[3] / "packages" / "python" / "db-migrations"


def _sync_url() -> str:
    return os.environ["TEST_DATABASE_URL"]


def _async_url() -> str:
    return _sync_url().replace("postgresql://", "postgresql+asyncpg://", 1)


async def _wipe() -> None:
    engine = create_async_engine(_async_url())
    async with engine.begin() as c:
        await c.execute(text("DROP SCHEMA IF EXISTS onboard CASCADE"))
        await c.execute(text("DROP SCHEMA public CASCADE"))
        await c.execute(text("CREATE SCHEMA public"))
    await engine.dispose()


@pytest.fixture(scope="session")
def database() -> None:
    """Rebuild the database once per run, with the real shared migrations."""
    if not os.getenv("TEST_DATABASE_URL"):
        pytest.skip("TEST_DATABASE_URL not set")
    asyncio.run(_wipe())
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", "alembic.ini", "upgrade", "head"],
        cwd=MIGRATIONS,
        env={**os.environ, "DATABASE_URL": _sync_url()},
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest_asyncio.fixture
async def engine(database: None) -> AsyncIterator[AsyncEngine]:
    eng = create_async_engine(_async_url())
    async with eng.begin() as c:
        # The API commits, so clean up by hand. Not TRUNCATE ... CASCADE: tenant points at
        # user (created_by), so that would also wipe the reserved internal tenant.
        for statement in (
            "DELETE FROM onboard.user_group",
            "DELETE FROM onboard.auth_group_permission",
            "DELETE FROM onboard.auth_group",
            "DELETE FROM onboard.auth_permission",
            "DELETE FROM onboard.user_addon_info",
            "DELETE FROM onboard.user_tenant",
            'DELETE FROM onboard."user"',
            "DELETE FROM onboard.tenant WHERE tenant_type = 'external'",
        ):
            await c.execute(text(statement))
        await seed_permission_matrix(c)
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture
async def real_client(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[AsyncClient]:
    """The production path: no dependency override, the app's own engine from DATABASE_URL."""
    from app.db.engine import dispose_engine

    monkeypatch.setenv("DATABASE_URL", _sync_url())
    app.dependency_overrides.clear()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    await dispose_engine()


@pytest_asyncio.fixture
async def client(engine: AsyncEngine) -> AsyncIterator[AsyncClient]:
    maker = async_sessionmaker(engine, expire_on_commit=False)

    async def _session() -> AsyncIterator[AsyncSession]:
        async with maker() as session:
            yield session

    app.dependency_overrides[get_session] = _session
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()
