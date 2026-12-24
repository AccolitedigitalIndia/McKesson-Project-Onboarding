"""Fixtures: a real PostgreSQL database built by the shared migrations.

Set TEST_DATABASE_URL to a THROWAWAY database: the tests wipe it (the public and onboard
schemas) and rebuild it with packages/python/mckesson-onboard-db. Without it the database tests
are skipped.

    docker run -d --name bff-internal-test-db -e POSTGRES_PASSWORD=postgres \\
        -e POSTGRES_DB=bff_internal_test -p 5442:5432 postgres:16
    TEST_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:5442/bff_internal_test pytest
"""

# ruff: noqa: E402  (the environment is set before the app is imported)

from __future__ import annotations

import os

os.environ.setdefault("LOG_TO_FILE", "false")
# `app.main` builds the app when it is imported (at collection, before any fixture runs), and
# SESSION_BACKEND defaults to db, which needs a database and keys. The suite runs on the in-process
# login, allowed only in local development; the db-mode tests put the
# database session backend on the app themselves. Assigned, not defaulted: a developer's own
# SESSION_BACKEND=db must not reach the suite.
os.environ["ENVIRONMENT"] = "local"
os.environ["SESSION_BACKEND"] = "memory"
for _name in (
    "SESSION_REFRESH_TOKEN_KEYS",
    "SERVICE_TOKEN_PRIVATE_KEY_PEM",
    "SERVICE_TOKEN_KID",
    "SIGNIN_GATEWAY",
    "STAFF_PENDING_URL",
):
    os.environ.pop(_name, None)

import asyncio
import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
import pytest_asyncio
from app.db.engine import dispose_engine, get_engine, get_sessionmaker
from app.main import app
from httpx import ASGITransport, AsyncClient
from login_support import (  # noqa: F401  (fixtures for every test module)
    okta,
    rsa_key,
    signing,
    use_engine,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from testing.db_fixtures import (  # noqa: F401  (fixtures for every test module)
    customer_backend,
    db_app,
    staff_backend,
)
from testing.seed import seed_permission_matrix
from testing.staff_client import fresh_cases  # noqa: F401  (a fixture for the case tests)

# The shared database sign-in helpers (FakeOkta, the backend, users) run on this app's own engine.
use_engine(get_engine, get_sessionmaker, dispose_engine)

REPO = Path(__file__).resolve().parents[2]
MIGRATIONS = REPO / "packages" / "python" / "mckesson-onboard-db"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Mark every test that uses the database `integration` (as the other packages do), and fail
    the run, rather than skip, when CI requires the integration tests but has no database."""
    if os.environ.get("REQUIRE_INTEGRATION") and not os.environ.get("TEST_DATABASE_URL"):
        pytest.exit("REQUIRE_INTEGRATION is set but TEST_DATABASE_URL is not", returncode=2)
    for item in items:
        if {"engine", "database"} & set(getattr(item, "fixturenames", ())):
            item.add_marker(pytest.mark.integration)


def _sync_url() -> str:
    return os.environ["TEST_DATABASE_URL"]


def _async_url() -> str:
    return _sync_url().replace("postgresql://", "postgresql+asyncpg://", 1)


async def _wipe() -> None:
    engine = create_async_engine(_async_url())
    async with engine.begin() as c:
        # the workflow schemas (migration WFE_0001) reference onboard, so they go first
        await c.execute(text("DROP SCHEMA IF EXISTS runtime CASCADE"))
        await c.execute(text("DROP SCHEMA IF EXISTS config CASCADE"))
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
        env={
            **os.environ,
            "DATABASE_URL": _sync_url(),
            # alembic's env.py imports mckesson_db: needs no PYTHONPATH from the caller.
            "PYTHONPATH": os.pathsep.join(
                [str(MIGRATIONS / "src"), os.environ.get("PYTHONPATH", "")]
            ),
        },
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr


# What a test leaves behind. Sessions first (they point at users). The reserved tenants (the
# internal one and the unassigned external one, ids 00000000-...-0000000000NN) are part of the
# migrated schema and stay.
_CLEAN = (
    "DELETE FROM onboard.user_session",
    # The onboarding settings migration seeds a version and a date, both authored by the system
    # user.
    "DELETE FROM config.onboarding_settings",
    "DELETE FROM config.config_parameter WHERE param_key = 'onboarding_settings_freeze_from'",
    "DELETE FROM onboard.user_group",
    "DELETE FROM onboard.auth_group_permission",
    "DELETE FROM onboard.auth_group",
    "DELETE FROM onboard.auth_permission",
    "DELETE FROM onboard.user_addon_info",
    "DELETE FROM onboard.user_tenant",
    # seeded by OSET_0001 and authored by the system user, which the user delete below removes
    "DELETE FROM config.onboarding_settings",
    "DELETE FROM config.config_parameter WHERE param_key = 'onboarding_settings_freeze_from'",
    # the Step 1 clock (CLOCK_0001), authored by the same system user
    "DELETE FROM runtime.sla_clock_event",
    "DELETE FROM config.sla_milestone",
    "DELETE FROM config.sla_clock",
    'DELETE FROM onboard."user"',
    "DELETE FROM onboard.tenant WHERE tenant_type = 'external'"
    " AND uid::text NOT LIKE '00000000-0000-0000-0000-0000000000%'",
)


@pytest_asyncio.fixture
async def engine(database: None, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[AsyncEngine]:
    """The test database with the demo permission matrix of testing/seed.py, and the app's own
    engine (DATABASE_URL) pointed at it: the interceptor reads permissions through that engine."""
    monkeypatch.setenv("DATABASE_URL", _sync_url())
    await dispose_engine()
    eng = create_async_engine(_async_url())
    async with eng.begin() as c:
        # The API commits, so clean up by hand (not TRUNCATE ... CASCADE: tenant points at user).
        for statement in _CLEAN:
            await c.execute(text(statement))
        await seed_permission_matrix(c)
    yield eng
    async with eng.begin() as c:
        for statement in _CLEAN:
            await c.execute(text(statement))
    await eng.dispose()
    await dispose_engine()


@pytest_asyncio.fixture
async def client(engine: AsyncEngine) -> AsyncIterator[AsyncClient]:
    """The production path: the app's own engine from DATABASE_URL, no dependency override."""
    app.dependency_overrides.clear()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()
