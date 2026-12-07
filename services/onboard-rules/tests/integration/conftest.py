"""Real-PostgreSQL fixtures. Everything here is skipped without TEST_DATABASE_URL.

    TEST_DATABASE_URL=postgresql://onboard:onboard@localhost:5434/onboard_rules_test \
        poetry run pytest

The schema is created by running the real Alembic migrations (never
`metadata.create_all`), so every integration run also exercises the migrations.
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Callable, Coroutine, Iterator
from pathlib import Path
from typing import Any, TypeVar
from urllib.parse import urlsplit

import pytest
from alembic import command
from alembic.config import Config
from app.config import Settings
from app.db.engine import normalize_url
from app.main import create_app
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncConnection,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import NullPool

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL", "")
SERVICE_ROOT = Path(__file__).resolve().parents[2]

T = TypeVar("T")


def pytest_configure(config: pytest.Config) -> None:
    if not TEST_DATABASE_URL:
        # CI sets REQUIRE_INTEGRATION_DB=1 in the Postgres step so a lost
        # TEST_DATABASE_URL fails loudly instead of silently skipping.
        if os.getenv("REQUIRE_INTEGRATION_DB") == "1":
            raise pytest.UsageError("REQUIRE_INTEGRATION_DB=1 but TEST_DATABASE_URL is not set")
        return
    # These tests DROP this service's schema. Refuse anything that isn't
    # obviously a throwaway database, so a DATABASE_URL pasted into
    # TEST_DATABASE_URL can't wipe a shared dev/staging database.
    db_name = urlsplit(TEST_DATABASE_URL).path.lstrip("/")
    if not db_name.endswith("_test"):
        raise pytest.UsageError(
            f"TEST_DATABASE_URL must name a database ending in '_test' (got {db_name!r}); "
            "the integration tests wipe it."
        )


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    here = Path(__file__).parent
    for item in items:
        if here in Path(str(item.fspath)).parents:
            item.add_marker(pytest.mark.integration)
            if not TEST_DATABASE_URL:
                item.add_marker(pytest.mark.skip(reason="TEST_DATABASE_URL not set"))


@pytest.fixture
def alembic_config(monkeypatch: pytest.MonkeyPatch) -> Config:
    monkeypatch.setenv("DATABASE_URL", TEST_DATABASE_URL)
    cfg = Config(str(SERVICE_ROOT / "alembic.ini"))
    cfg.attributes["configure_logging"] = False  # keep pytest's log capture intact
    return cfg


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


def run_session(fn: Callable[[AsyncSession], Coroutine[Any, Any, T]]) -> T:
    """Run `fn(session)` in one ORM session and transaction (commits on success)."""

    async def _go() -> T:
        engine = create_async_engine(normalize_url(TEST_DATABASE_URL), poolclass=NullPool)
        try:
            async with async_sessionmaker(engine, expire_on_commit=False)() as session:
                async with session.begin():
                    return await fn(session)
        finally:
            await engine.dispose()

    return asyncio.run(_go())


@pytest.fixture
def session_runner() -> Callable[[Callable[[AsyncSession], Coroutine[Any, Any, Any]]], Any]:
    return run_session


@pytest.fixture
def db_runner() -> Callable[[Callable[[AsyncConnection], Coroutine[Any, Any, Any]]], Any]:
    return run_db


@pytest.fixture
def empty_database(alembic_config: Config) -> Config:
    """Start from a database with none of this service's tables."""
    command.downgrade(alembic_config, "base")
    return alembic_config


@pytest.fixture
def migrated_database(empty_database: Config) -> Iterator[Config]:
    command.upgrade(empty_database, "head")
    yield empty_database
    command.downgrade(empty_database, "base")


@pytest.fixture
def client(
    migrated_database: Config, make_settings: Callable[[str], Settings]
) -> Iterator[TestClient]:
    async def _truncate(conn: AsyncConnection) -> None:
        await conn.execute(text("TRUNCATE rules_editor.rules, rules_editor.approvals CASCADE"))

    run_db(_truncate)
    with TestClient(create_app(make_settings(TEST_DATABASE_URL))) as test_client:
        yield test_client
