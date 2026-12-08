"""Fakes for the two interfaces, a tiny app builder, and the throwaway database (integration)."""

from __future__ import annotations

import asyncio
import dataclasses
import os
import subprocess
import sys
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest
import pytest_asyncio
from fastapi import Depends, FastAPI, HTTPException, Request
from mckesson_db import normalize_url
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from authz_core.interceptor import Interceptor
from authz_core.types import Caller


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Tests that need a database are marked ``integration``; they skip without one.

    A job that provides a database should set REQUIRE_INTEGRATION, so a missing TEST_DATABASE_URL
    fails the build instead of skipping. No such job exists yet: without one these tests skip.
    """
    has_database = bool(os.environ.get("TEST_DATABASE_URL"))
    if os.environ.get("REQUIRE_INTEGRATION") and not has_database:
        pytest.exit("REQUIRE_INTEGRATION is set but TEST_DATABASE_URL is not", returncode=2)
    skip = pytest.mark.skip(reason="TEST_DATABASE_URL is not set")
    for item in items:
        if item.get_closest_marker("integration") and not has_database:
            item.add_marker(skip)


USER = uuid.UUID("00000000-0000-0000-0000-0000000000a1")
SESSION = uuid.UUID("00000000-0000-0000-0000-0000000000b1")


def user_caller(uid: uuid.UUID = USER) -> Caller:
    return Caller(
        user_uid=uid,
        user_type="internal",
        tenant_uids=frozenset(),
        session_uid=SESSION,
        idp_user_id="00uTEST",
        trusted_service=False,
    )


TRUSTED = Caller(
    user_uid=None,
    user_type=None,
    tenant_uids=frozenset(),
    session_uid=None,
    idp_user_id=None,
    trusted_service=True,
)


@dataclass
class FakeResolver:
    """``x-user: <uuid>`` is a signed-in user, ``x-service: yes`` a trusted service with no name,
    ``x-service: <name>`` a trusted service called <name>; else 401."""

    calls: list[bool] = field(default_factory=list)  # the trusted_only flag of each call

    async def resolve(self, request: Request, *, trusted_only: bool) -> Caller:
        self.calls.append(trusted_only)
        service = request.headers.get("x-service")
        if service == "yes":
            return TRUSTED
        if service:
            return dataclasses.replace(TRUSTED, service_name=service)
        user = request.headers.get("x-user")
        if user and not trusted_only:
            return user_caller(uuid.UUID(user))
        raise HTTPException(status_code=401, detail="Unauthorized")


@dataclass
class FakeSource:
    """Codes per user; a user missing from ``codes`` has no row (None)."""

    codes: dict[uuid.UUID, frozenset[str]] = field(default_factory=dict)
    error: Exception | None = None
    delay: float = 0.0
    reads: int = 0

    async def codes_for(self, caller: Caller) -> frozenset[str] | None:
        self.reads += 1
        if self.delay:
            await asyncio.sleep(self.delay)
        if self.error is not None:
            raise self.error
        assert caller.user_uid is not None
        return self.codes.get(caller.user_uid)


def new_app(
    resolver: FakeResolver | None = None,
    source: FakeSource | None = None,
    *,
    lookup_timeout: float = 3.0,
) -> tuple[FastAPI, Interceptor]:
    interceptor = Interceptor(
        resolver or FakeResolver(), source or FakeSource(), lookup_timeout=lookup_timeout
    )
    return FastAPI(dependencies=[Depends(interceptor)]), interceptor


def client(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://svc")


# --- the throwaway PostgreSQL database (integration tests) ---------------------------------------

MIGRATIONS = Path(__file__).resolve().parents[2] / "db-migrations"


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
