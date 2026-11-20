"""Real-PostgreSQL fixtures. Everything here is skipped without TEST_DATABASE_URL.

    TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/mckesson_test poetry run pytest

The schema comes from the shared `packages/python/db-migrations` Alembic migrations, run to head
(never `metadata.create_all`), so every integration run also exercises them. Only rows in
`onboard.user` are deleted between tests; the seeded tenants stay.
"""

from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from collections.abc import Callable, Coroutine, Iterator
from pathlib import Path
from typing import Any, TypeVar
from urllib.parse import urlsplit

import httpx
import pytest
from app.config import Settings
from app.db.engine import normalize_url
from app.main import create_app
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, create_async_engine
from sqlalchemy.pool import NullPool

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL", "")
MIGRATIONS = Path(__file__).resolve().parents[4] / "packages" / "python" / "db-migrations"

T = TypeVar("T")


def pytest_configure(config: pytest.Config) -> None:
    if not TEST_DATABASE_URL:
        # CI sets REQUIRE_INTEGRATION_DB=1 so a lost TEST_DATABASE_URL fails loudly.
        if os.getenv("REQUIRE_INTEGRATION_DB") == "1":
            raise pytest.UsageError("REQUIRE_INTEGRATION_DB=1 but TEST_DATABASE_URL is not set")
        return
    # These tests delete rows from onboard.user. Refuse anything that is not obviously a
    # throwaway database, so a DATABASE_URL pasted here cannot wipe a shared one.
    db_name = urlsplit(TEST_DATABASE_URL).path.lstrip("/")
    if "test" not in db_name.lower():
        raise pytest.UsageError(
            f"TEST_DATABASE_URL must name a database containing 'test' (got {db_name!r})"
        )


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    here = Path(__file__).parent
    for item in items:
        if here in Path(str(item.fspath)).parents:
            item.add_marker(pytest.mark.integration)
            if not TEST_DATABASE_URL:
                item.add_marker(pytest.mark.skip(reason="TEST_DATABASE_URL not set"))


def run_db(fn: Callable[[AsyncConnection], Coroutine[Any, Any, T]]) -> T:
    """Run `fn(conn)` on a throwaway connection to the test database."""

    async def _go() -> T:
        engine = create_async_engine(normalize_url(TEST_DATABASE_URL), poolclass=NullPool)
        try:
            async with engine.begin() as conn:
                return await fn(conn)
        finally:
            await engine.dispose()

    return asyncio.run(_go())


@pytest.fixture(scope="session")
def migrated_database() -> str:
    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(MIGRATIONS / "alembic.ini"), "upgrade", "head"],
        check=True,
        cwd=MIGRATIONS,
        env={**os.environ, "DATABASE_URL": TEST_DATABASE_URL},
    )
    return TEST_DATABASE_URL


@pytest.fixture
def db_runner() -> Callable[[Callable[[AsyncConnection], Coroutine[Any, Any, Any]]], Any]:
    return run_db


@pytest.fixture
def okta_calls() -> list[httpx.Request]:
    return []


@pytest.fixture
def okta_handler() -> dict[str, Callable[[httpx.Request], httpx.Response]]:
    """Tests set handler['fn'] to script Okta's answers."""
    return {}


@pytest.fixture
def client(
    migrated_database: str,
    make_settings: Callable[..., Settings],
    okta_calls: list[httpx.Request],
    okta_handler: dict[str, Callable[[httpx.Request], httpx.Response]],
) -> Iterator[TestClient]:
    async def _clean(conn: AsyncConnection) -> None:
        await conn.execute(text('DELETE FROM onboard."user"'))

    run_db(_clean)

    def handle(request: httpx.Request) -> httpx.Response:
        okta_calls.append(request)
        return okta_handler["fn"](request)

    app = create_app(
        make_settings(migrated_database),
        okta_transport=httpx.MockTransport(handle),
    )
    with TestClient(app) as test_client:
        yield test_client
    run_db(_clean)
