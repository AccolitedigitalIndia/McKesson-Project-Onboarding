"""GET /me on first sign-in turns an `invited` onboard.user into `active` (real PostgreSQL).

Skipped unless TEST_DATABASE_URL is set. The database must be throwaway (its name contains `test`);
the shared migrations are applied to it, and only rows in onboard.user are deleted:

    TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/mckesson_test pytest -k first_signin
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
UNASSIGNED = "00000000-0000-0000-0000-000000000002"
ISSUER = "https://idp.example/oauth2/default"


@pytest_asyncio.fixture
async def pg(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[None]:
    url = os.environ["TEST_DATABASE_URL"]
    if "test" not in urlsplit(url).path.lower():
        pytest.exit("TEST_DATABASE_URL must name a database containing 'test'")
    subprocess.run(
        # Runs in the db environment (this service does not install mckesson_db).
        ["poetry", "run", "alembic", "-c", "alembic.ini", "upgrade", "head"],
        check=True,
        shell=sys.platform == "win32",
        cwd=MIGRATIONS,
        # Drop the active venv so poetry picks db' own environment.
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


async def _invite(email: str, status: str = "invited") -> None:
    async with get_engine().begin() as conn:
        uid = (
            await conn.execute(
                text(
                    'INSERT INTO onboard."user" (user_type, email, display_name, status) '
                    "VALUES ('external', :e, 'Dr Patel', :s) RETURNING uid"
                ),
                {"e": email, "s": status},
            )
        ).scalar_one()
        await conn.execute(
            text("INSERT INTO onboard.user_tenant (user_uid, tenant_uid) VALUES (:u, :t)"),
            {"u": uid, "t": UNASSIGNED},
        )
        await conn.execute(
            text(
                "INSERT INTO onboard.user_addon_info (user_uid, okta_login, okta_status) "
                "VALUES (:u, :e, 'PROVISIONED')"
            ),
            {"u": uid, "e": email},
        )


async def _row() -> tuple[str, str | None, bool, str | None, str]:
    """(user status, Okta id, last_login_at set?, Okta status, sync state)."""
    async with get_engine().connect() as conn:
        r = (
            await conn.execute(
                text(
                    "SELECT u.status, a.okta_user_id, u.last_login_at IS NOT NULL, "
                    'a.okta_status, a.sync_state FROM onboard."user" u '
                    "JOIN onboard.user_addon_info a ON a.user_uid = u.uid"
                )
            )
        ).one()
    return (r[0], r[1], r[2], r[3], r[4])


async def test_first_sign_in_activates_the_invited_user(pg: None) -> None:
    await _invite("Dr.Patel@example.com")

    assert await onboard_users.activate_invited_user(
        email="dr.patel@EXAMPLE.com", idp_user_id="00u1"
    )

    # The Okta id is recorded (it was not stored at invite time here), the sign-in is stamped.
    assert await _row() == ("active", "00u1", True, "ACTIVE", "synced")
    assert await onboard_users.is_already_linked("00u1") is True


async def test_a_disabled_user_is_not_reactivated(pg: None) -> None:
    await _invite("a@example.com", status="disabled")
    assert not await onboard_users.activate_invited_user(email="a@example.com", idp_user_id="00u1")
    assert (await _row())[0] == "disabled"


async def test_someone_never_invited_is_ignored(pg: None) -> None:
    await _invite("a@example.com")
    assert not await onboard_users.activate_invited_user(email="b@example.com", idp_user_id="00u9")
    assert (await _row())[0] == "invited"


async def test_without_an_oidc_issuer_the_user_is_still_activated(
    pg: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("OIDC_ISSUER")
    monkeypatch.delenv("OKTA_ISSUER", raising=False)
    await _invite("a@example.com")
    assert await onboard_users.activate_invited_user(email="a@example.com", idp_user_id="user-a")
    assert await _row() == ("active", None, True, "ACTIVE", "synced")  # a mock id is not recorded
