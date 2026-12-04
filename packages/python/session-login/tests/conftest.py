"""Fixtures for the database sign-in backend tests: skip without a database, and an engine."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import pytest_asyncio
from sqlalchemy import text

from tests.engine import dispose_engine, get_engine
from tests.login_support import (  # noqa: F401  (pytest fixtures shared by the test modules)
    backend,
    db,
    migrated,
    okta,
    rsa_key,
    signing,
)

MIGRATIONS = Path(__file__).resolve().parents[2] / "db-migrations"
ISSUER = "https://idp.example/oauth2/default"


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Fail the run, rather than skip, when CI requires the integration tests but has no database."""
    if os.environ.get("REQUIRE_INTEGRATION") and not os.environ.get("TEST_DATABASE_URL"):
        pytest.exit("REQUIRE_INTEGRATION is set but TEST_DATABASE_URL is not", returncode=2)


@pytest_asyncio.fixture
async def pg(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    """A migrated throwaway database with no users in it."""
    url = os.environ["TEST_DATABASE_URL"]
    if "test" not in urlsplit(url).path.lower():
        pytest.exit("TEST_DATABASE_URL must name a database containing 'test'")
    subprocess.run(
        # Runs in the db-migrations environment (this package does not install alembic).
        ["poetry", "run", "alembic", "-c", "alembic.ini", "upgrade", "head"],
        check=True,
        shell=sys.platform == "win32",
        cwd=MIGRATIONS,
        # Drop the active venv so poetry picks db-migrations' own environment.
        env={
            **{k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "POETRY_ACTIVE")},
            "DATABASE_URL": url,
        },
    )
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("OIDC_ISSUER", ISSUER)
    await dispose_engine()
    async with get_engine().begin() as conn:
        await conn.execute(text('DELETE FROM onboard."user"'))
    yield
    async with get_engine().begin() as conn:
        await conn.execute(text('DELETE FROM onboard."user"'))
    await dispose_engine()
