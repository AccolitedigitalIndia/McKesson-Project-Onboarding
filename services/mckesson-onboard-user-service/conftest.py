"""Shared fixtures. Integration tests need TEST_DATABASE_URL, a throwaway PostgreSQL database."""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
import pytest
import pytest_asyncio
from mckesson_db import normalize_url
from mckesson_db.constants import SYSTEM_USER_UID
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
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
    engine = create_async_engine(normalize_url(database_url))
    async with engine.begin() as conn:
        # Users only: TRUNCATE ... CASCADE would also wipe tenant, and the seeded McKesson row.
        # Memberships first: a link's created_by can name another user, which blocks that delete.
        await conn.execute(text("DELETE FROM onboard.user_tenant"))
        # Roles and permissions the tests made (names start with "t."): their author is a user.
        # The roles migration 0008 seeds are left alone.
        await conn.execute(text("DELETE FROM onboard.user_group"))
        await conn.execute(text("DELETE FROM onboard.auth_group WHERE group_name LIKE 't.%'"))
        await conn.execute(text("DELETE FROM onboard.auth_permission WHERE code LIKE 't.%'"))
        # Profiles first: one a user made for another can name the system user as its author.
        await conn.execute(text("DELETE FROM onboard.user_addon_info"))
        await conn.execute(text("DELETE FROM config.onboarding_settings"))  # seeded by OSET_0001
        await conn.execute(
            text(
                "DELETE FROM config.config_parameter "
                "WHERE param_key = 'onboarding_settings_freeze_from'"
            )
        )
        await conn.execute(text('DELETE FROM onboard."user"'))
    await engine.dispose()

    app = create_app(make_settings(database_url))
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test", auth=AsTheRouteCaller(app)
        ) as c:
            yield c


@pytest_asyncio.fixture
async def system_user(database_url: str, client: httpx.AsyncClient) -> None:
    """Puts back the system user the service writes as (rows it makes for itself carry it in their
    audit columns). `client` wipes all users, this one included, so a test that needs it asks."""
    engine = create_async_engine(normalize_url(database_url))
    async with engine.begin() as conn:
        await conn.execute(
            text(
                'INSERT INTO onboard."user" (uid, user_type, email, display_name, status) '
                "VALUES (:u, 'internal', 'workflow-engine@system.invalid', 'Workflow engine', "
                "'disabled') ON CONFLICT DO NOTHING"
            ),
            {"u": SYSTEM_USER_UID},
        )
    await engine.dispose()


@pytest_asyncio.fixture
async def new_tenant(database_url: str) -> AsyncIterator[Callable[..., Awaitable[str]]]:
    """Factory: inserts an external tenant and returns its uid. Cleaned up after the test."""
    engine = create_async_engine(normalize_url(database_url))
    created: list[str] = []

    async def make(code: str | None = None) -> str:
        code = code or "T" + uuid.uuid4().hex[:10].upper()
        async with engine.begin() as conn:
            row = await conn.execute(
                text(
                    "INSERT INTO onboard.tenant (tenant_code, tenant_type, name) "
                    "VALUES (:c, 'external', :n) RETURNING uid"
                ),
                {"c": code, "n": code},
            )
            uid = str(row.scalar_one())
        created.append(uid)
        return uid

    yield make
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM onboard.user_tenant"))
        # Profiles first: one a user made for another can name the system user as its author.
        await conn.execute(text("DELETE FROM onboard.user_addon_info"))
        await conn.execute(text("DELETE FROM config.onboarding_settings"))  # seeded by OSET_0001
        await conn.execute(
            text(
                "DELETE FROM config.config_parameter "
                "WHERE param_key = 'onboarding_settings_freeze_from'"
            )
        )
        await conn.execute(text('DELETE FROM onboard."user"'))
        for uid in created:
            await conn.execute(text("DELETE FROM onboard.tenant WHERE uid = :u"), {"u": uid})
    await engine.dispose()


@pytest.fixture
def logs() -> Iterator[list[dict[str, Any]]]:
    """The structured log entries emitted while a test runs (``structlog.testing``)."""
    with capture_logs() as captured:
        yield captured


@pytest.fixture(autouse=True)
def audit_records(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    """The audit records the audited routes wrote (MPL-1184). A unit test (tests/) has no database,
    so the writer is replaced by a list; an integration test (itests/) writes the real table."""
    from audit_core import decorator

    records: list[Any] = []
    if "itests" not in request.node.nodeid.replace("\\", "/"):

        async def record(factory: object, audit_record: Any) -> None:
            records.append(audit_record)

        monkeypatch.setattr(decorator, "write_record", record)
        # the audited routes ask for the request's session (a dependency): there is no database,
        # so every app built in a unit test gets a factory of stand-in sessions
        from fastapi import FastAPI

        real_init = FastAPI.__init__

        def init_with_stand_in(self: FastAPI, *args: Any, **kwargs: Any) -> None:
            real_init(self, *args, **kwargs)
            self.state.session_factory = StandInSession

        monkeypatch.setattr(FastAPI, "__init__", init_with_stand_in)
    return records


class StandInSession:
    """What ``get_session`` opens in a unit test: nothing, there is no database."""

    async def __aenter__(self) -> StandInSession:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def rollback(self) -> None:
        return None
