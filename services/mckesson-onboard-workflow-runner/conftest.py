"""Shared fixtures. Integration tests need a throwaway PostgreSQL database of their own.

``WORKFLOW_TEST_DATABASE_URL`` names it; without it ``TEST_DATABASE_URL`` is used (a developer with
one throwaway database). These tests take the workflow schemas off and put them back (the
``fresh_workflow_schema`` fixture), so in CI they get a database no other package shares: another
package's tests running at the same time would find its tables dropped under it.
"""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from testing.support import SERVICE_ENV

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS = REPO_ROOT / "packages" / "python" / "mckesson-onboard-db"


@pytest.fixture(autouse=True)
def _service_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Settings the runner cannot start without: the services it calls. Every test that builds
    ``get_settings()`` gets them; a test about a missing one removes it itself."""
    for name, value in SERVICE_ENV.items():
        monkeypatch.setenv(name, value)


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    if os.environ.get("REQUIRE_INTEGRATION") and not _test_url() and not _only_kafka(items):
        # CI sets REQUIRE_INTEGRATION: a missing database URL must fail the build, not skip.
        pytest.exit(
            "REQUIRE_INTEGRATION is set but neither WORKFLOW_TEST_DATABASE_URL nor "
            "TEST_DATABASE_URL is",
            returncode=2,
        )
    skip = pytest.mark.skip(reason="WORKFLOW_TEST_DATABASE_URL / TEST_DATABASE_URL is not set")
    for item in items:
        if "itests/" in item.nodeid.replace("\\", "/"):
            item.add_marker(pytest.mark.integration)
            # the Kafka test needs a broker (KAFKA_TEST_BOOTSTRAP), never the database
            if not _test_url() and "test_ingest_kafka" not in item.nodeid:
                item.add_marker(skip)


def _only_kafka(items: list[pytest.Item]) -> bool:
    """The Kafka job runs the one integration file that needs no database."""
    return bool(items) and all("test_ingest_kafka" in item.nodeid for item in items)


def _test_url() -> str | None:
    """The database these tests may drop and recreate the workflow schemas in."""
    return os.environ.get("WORKFLOW_TEST_DATABASE_URL") or os.environ.get("TEST_DATABASE_URL")


def _db_name(url: str) -> str:
    return urlsplit(url).path.lstrip("/")


def _with_database(url: str, name: str) -> str:
    parts = urlsplit(url)
    return parts._replace(path=f"/{name}").geturl()


def _admin(url: str, sql: str) -> None:
    """Run one statement on the server's maintenance database (CREATE/DROP DATABASE)."""
    import asyncio

    import asyncpg

    async def run() -> None:
        plain = _with_database(url, "postgres").replace("postgresql+asyncpg://", "postgresql://")
        conn = await asyncpg.connect(plain)
        try:
            await conn.execute(sql)
        finally:
            await conn.close()

    asyncio.run(run())


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    """A database of this run's own, migrated to head. Refuses anything that is not clearly a test
    DB.

    The integration tests commit the published workflow (the services they start read it through
    their own connections), and a published version can be neither changed nor taken back. So the
    run makes a database for itself, named after the one it was given with a random suffix, and
    drops it at the end; the given database is never written to. If the server will not make one
    (no CREATEDB), the given database is used as it is: it must then be empty of an earlier run.
    """
    base = _test_url()
    assert base is not None  # the integration tests are skipped without it
    if "test" not in _db_name(base).lower():
        pytest.exit(f"refusing to use database {_db_name(base)!r}: its name must contain 'test'")
    if base == os.environ.get("DATABASE_URL"):
        pytest.exit("the test database URL must differ from DATABASE_URL")
    name = f"{_db_name(base)}_run{uuid.uuid4().hex[:8]}"
    url, own = _with_database(base, name), True
    try:
        _admin(base, f'CREATE DATABASE "{name}"')
    except Exception:  # no CREATEDB: use the database as given
        url, own = base, False
    try:
        _alembic(url, "upgrade", "head")
        yield url
    finally:
        if own:
            _admin(base, f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


def _alembic(url: str, *args: str) -> None:
    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(MIGRATIONS / "alembic.ini"), *args],
        check=True,
        cwd=MIGRATIONS,
        env={**os.environ, "DATABASE_URL": url},
    )


@pytest.fixture(scope="session")
def fresh_workflow_schema(database_url: str) -> str:
    """The config and runtime schemas, empty.

    An approved rule version cannot be changed or deleted, so a database that an earlier run
    seeded would keep what that run wrote. Downgrading to MTIS_0001 (every ``WFE_`` migration,
    WFE_0001 to the newest, comes off) and upgrading to head drops the two schemas and creates
    them again, so every run starts from nothing. It does that to the whole database it is given:
    nothing else may use it while the tests run.
    """
    _alembic(database_url, "downgrade", "MTIS_0001")
    _alembic(database_url, "upgrade", "head")
    return database_url


@pytest.fixture(autouse=True)
def _service_addresses(monkeypatch: pytest.MonkeyPatch) -> None:
    """``get_settings()`` needs the user-service and configurator-service addresses and keys."""
    monkeypatch.setenv("USER_SERVICE_URL", "http://user-service:8003/")
    monkeypatch.setenv("USER_SERVICE_TOKEN", "u" * 24)
    monkeypatch.setenv("CONFIGURATOR_SERVICE_URL", "http://configurator-service:8010/")
    monkeypatch.setenv("CONFIGURATOR_SERVICE_TOKEN", "c" * 24)
