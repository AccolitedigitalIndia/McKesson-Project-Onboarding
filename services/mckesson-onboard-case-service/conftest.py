"""Shared fixtures. Integration tests need TEST_DATABASE_URL, a throwaway PostgreSQL database."""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
import pytest
import pytest_asyncio
from mckesson_db import normalize_url
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from structlog.testing import capture_logs

from app.main import create_app
from testing.helpers import AsTheRouteCaller, make_settings
from testing.sql_files import scripts, statements, v2_scripts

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


@pytest_asyncio.fixture(scope="session")
async def seeded_database(database_url: str) -> str:
    """The throwaway database with the reference data and the V2 workflow published, COMMITTED
    (the service commits its own writes, so a rolled-back seed would not be seen). Seeded once
    and kept: an approved workflow cannot be changed or deleted, so a later run finds it there."""
    engine = create_async_engine(normalize_url(database_url))
    async with engine.begin() as conn:
        published = (
            await conn.execute(text("SELECT count(*) FROM config.workflow_current_version"))
        ).scalar_one()
        if not published:
            for path in [*scripts(), *v2_scripts()]:
                for statement in statements(path.read_text(encoding="utf-8")):
                    await conn.exec_driver_sql(statement)
    await engine.dispose()
    return database_url


@pytest_asyncio.fixture
async def tenant(seeded_database: str) -> AsyncIterator[uuid.UUID]:
    """An external customer tenant; it and the cases made in it are removed after the test."""
    engine = create_async_engine(normalize_url(seeded_database))
    code = "CS" + uuid.uuid4().hex[:10].upper()
    async with engine.begin() as conn:
        uid = (
            await conn.execute(
                text(
                    "INSERT INTO onboard.tenant (tenant_code, tenant_type, name) "
                    "VALUES (:c, 'external', 'Patel Ophthalmology') RETURNING uid"
                ),
                {"c": code},
            )
        ).scalar_one()
    yield uid
    async with engine.begin() as conn:
        p = {"t": uid}
        await conn.execute(
            text("DELETE FROM runtime.onboarding_case_value WHERE tenant_uid = :t"), p
        )
        await conn.execute(text("DELETE FROM runtime.external_ref WHERE tenant_uid = :t"), p)
        await conn.execute(text("DELETE FROM runtime.tenant_id WHERE tenant_uid = :t"), p)
        await conn.execute(
            text("DELETE FROM runtime.onboarding_status_history WHERE tenant_uid = :t"), p
        )
        await conn.execute(
            text("DELETE FROM runtime.onboarding_case_account WHERE tenant_uid = :t"), p
        )
        await conn.execute(text("DELETE FROM runtime.onboarding_case WHERE tenant_uid = :t"), p)
        await conn.execute(text("DELETE FROM onboard.user_tenant WHERE tenant_uid = :t"), p)
        await conn.execute(text("DELETE FROM onboard.tenant WHERE uid = :t"), p)
    await engine.dispose()


@pytest_asyncio.fixture
async def client(seeded_database: str) -> AsyncIterator[httpx.AsyncClient]:
    """The service app on the throwaway database, signed in as the workflow runner."""
    app = create_app(make_settings(seeded_database))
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
