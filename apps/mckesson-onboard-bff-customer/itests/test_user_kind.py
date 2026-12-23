"""Is an email a staff member or a customer contact? (real PostgreSQL).

Skipped unless TEST_DATABASE_URL is set. The database must be throwaway (its name contains `test`);
the shared migrations are applied to it, and only rows in onboard.user are deleted:

    TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/mckesson_test pytest -k user_kind
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import AsyncIterator
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import pytest_asyncio
from app.data import onboard_users
from app.db.engine import dispose_engine, get_engine
from sqlalchemy import text

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set"
)

MIGRATIONS = Path(__file__).resolve().parents[3] / "packages" / "python" / "mckesson-onboard-db"
ISSUER = "https://idp.example/oauth2/default"


@pytest_asyncio.fixture
async def pg(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    url = os.environ["TEST_DATABASE_URL"]
    if "test" not in urlsplit(url).path.lower():
        pytest.exit("TEST_DATABASE_URL must name a database containing 'test'")
    subprocess.run(
        ["poetry", "run", "alembic", "-c", "alembic.ini", "upgrade", "head"],
        check=True,
        shell=sys.platform == "win32",
        cwd=MIGRATIONS,
        env={
            **{k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "POETRY_ACTIVE")},
            "DATABASE_URL": url,
        },
    )
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("OIDC_ISSUER", ISSUER)
    await dispose_engine()
    async with get_engine().begin() as conn:
        await conn.execute(text("DELETE FROM config.onboarding_settings"))  # seeded by OSET_0001
        await conn.execute(
            text(
                "DELETE FROM config.config_parameter "
                "WHERE param_key = 'onboarding_settings_freeze_from'"
            )
        )
        await conn.execute(text('DELETE FROM onboard."user"'))
    yield
    async with get_engine().begin() as conn:
        await conn.execute(text("DELETE FROM config.onboarding_settings"))  # seeded by OSET_0001
        await conn.execute(
            text(
                "DELETE FROM config.config_parameter "
                "WHERE param_key = 'onboarding_settings_freeze_from'"
            )
        )
        await conn.execute(text('DELETE FROM onboard."user"'))
    await dispose_engine()


async def _add(email: str, user_type: str, status: str = "active") -> None:
    async with get_engine().begin() as conn:
        await conn.execute(
            text(
                'INSERT INTO onboard."user" (user_type, email, display_name, status) '
                "VALUES (:t, :e, 'Test Person', :s)"
            ),
            {"t": user_type, "e": email, "s": status},
        )


async def test_a_staff_row_is_internal(pg: None) -> None:
    await _add("staff@example.com", "internal")
    assert await onboard_users.user_kind("staff@example.com") == "internal"


async def test_a_customer_row_is_external_in_any_status(pg: None) -> None:
    await _add("customer@example.com", "external", status="invited")
    assert await onboard_users.user_kind("customer@example.com") == "external"


async def test_the_match_ignores_case(pg: None) -> None:
    await _add("Mixed.Case@Example.com", "external")
    assert await onboard_users.user_kind("mixed.case@example.COM") == "external"


async def test_an_unknown_email_is_none(pg: None) -> None:
    assert await onboard_users.user_kind("nobody@example.com") is None


async def test_both_kinds_for_one_email_is_treated_as_staff(pg: None) -> None:
    await _add("both@example.com", "internal")
    await _add("both@example.com", "external")
    assert await onboard_users.user_kind("both@example.com") == "internal"
