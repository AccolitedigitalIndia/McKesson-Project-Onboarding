"""Shared fixtures. Integration tests need TEST_DATABASE_URL, a throwaway PostgreSQL database."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
import pytest
import pytest_asyncio
from structlog.testing import capture_logs

from app.main import create_app
from testing.helpers import AsTheRouteCaller, make_settings

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = REPO_ROOT / "packages" / "python" / "mckesson-onboard-db"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    if os.environ.get("REQUIRE_INTEGRATION") and not os.environ.get("TEST_DATABASE_URL"):
        # A job that provides a database sets REQUIRE_INTEGRATION (none does yet): a missing
        # URL must fail the build, not skip.
        pytest.exit("REQUIRE_INTEGRATION is set but TEST_DATABASE_URL is not", returncode=2)
    skip = pytest.mark.skip(reason="TEST_DATABASE_URL is not set")
    for item in items:
        if "itests/" in item.nodeid.replace("\\", "/"):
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
    """The service app on the throwaway database, signed in as the workflow runner."""
    app = create_app(make_settings(database_url))
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test", auth=AsTheRouteCaller(app)
        ) as c:
            yield c


@pytest.fixture
def logs() -> Iterator[list[dict[str, Any]]]:
    """The structured log entries emitted while a test runs (``structlog.testing``)."""
    with capture_logs() as captured:
        yield captured
