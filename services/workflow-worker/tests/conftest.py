"""Shared fixtures. Integration tests need TEST_DATABASE_URL, a throwaway PostgreSQL database."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from urllib.parse import urlsplit

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
MIGRATIONS = REPO_ROOT / "packages" / "python" / "db-migrations"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    if os.environ.get("REQUIRE_INTEGRATION") and not os.environ.get("TEST_DATABASE_URL"):
        # CI sets REQUIRE_INTEGRATION: a missing database URL must fail the build, not skip.
        pytest.exit("REQUIRE_INTEGRATION is set but TEST_DATABASE_URL is not", returncode=2)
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
    _alembic(url, "upgrade", "head")
    yield url


def _alembic(url: str, *args: str) -> None:
    subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(MIGRATIONS / "alembic.ini"), *args],
        check=True,
        cwd=MIGRATIONS,
        env={**os.environ, "DATABASE_URL": url, "WFE_ALLOW_DESTRUCTIVE_DOWNGRADE": "1"},
    )


@pytest.fixture(scope="session")
def fresh_workflow_schema(database_url: str) -> str:
    """The config and runtime schemas, empty.

    An approved rule version cannot be changed or deleted, so a database that an earlier run
    seeded would keep what that run wrote. Taking migration WFE_0001 off and putting it back drops
    the two schemas and creates them again, so every run starts from nothing.
    """
    _alembic(database_url, "downgrade", "MPL971_0001")
    _alembic(database_url, "upgrade", "head")
    return database_url
