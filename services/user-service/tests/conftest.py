"""Shared fixtures. Integration tests need TEST_DATABASE_URL, a throwaway PostgreSQL database."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.config import Settings
from app.main import create_app

REPO_ROOT = Path(__file__).resolve().parents[3]
MIGRATIONS = REPO_ROOT / "packages" / "python" / "db-migrations"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    skip = pytest.mark.skip(reason="TEST_DATABASE_URL is not set")
    for item in items:
        if "tests/integration" in item.nodeid.replace("\\", "/"):
            item.add_marker(pytest.mark.integration)
            if not os.environ.get("TEST_DATABASE_URL"):
                item.add_marker(skip)


def _db_name(url: str) -> str:
    return urlsplit(url).path.lstrip("/")


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    """The throwaway database, migrated to head. Refuses anything that is not clearly a test DB."""
    url = os.environ["TEST_DATABASE_URL"]
    if "test" not in _db_name(url).lower():
        pytest.exit(f"refusing to use database {_db_name(url)!r}: its name must contain 'test'")
    if url == os.environ.get("DATABASE_URL"):
        pytest.exit("TEST_DATABASE_URL must differ from DATABASE_URL")
    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(MIGRATIONS / "alembic.ini"), "upgrade", "head"],
        check=True,
        cwd=MIGRATIONS,
        env={**os.environ, "DATABASE_URL": url},
    )
    yield url


@pytest_asyncio.fixture
async def client(database_url: str) -> AsyncIterator[httpx.AsyncClient]:
    engine = create_async_engine(database_url.replace("postgresql://", "postgresql+asyncpg://", 1))
    async with engine.begin() as conn:
        # Users only; the seeded McKesson tenant stays. Break the audit self-references first.
        await conn.execute(text('TRUNCATE onboard."user" CASCADE'))
    await engine.dispose()

    app = create_app(Settings(database_url=database_url))
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c
