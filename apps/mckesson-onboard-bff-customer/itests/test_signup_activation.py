"""Sign-up completing activates the invited user (real PostgreSQL).

Skipped unless TEST_DATABASE_URL is set. The database must be throwaway (its name contains `test`);
the shared migrations are applied to it, and only rows in onboard.user are deleted:

    TEST_DATABASE_URL=postgresql://user:pass@localhost:5432/mckesson_test pytest -k signup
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
OKTA_ID = "00uINVITED"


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


async def _invite(email: str, okta_user_id: str | None = OKTA_ID, status: str = "invited") -> None:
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
                "INSERT INTO onboard.user_addon_info (user_uid, okta_login, okta_user_id, "
                "okta_status) VALUES (:u, :e, :o, 'PROVISIONED')"
            ),
            {"u": uid, "e": email, "o": okta_user_id},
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


EMAIL = "a@example.com"


async def _activate(okta_user_id: str = OKTA_ID, email: str = EMAIL) -> bool:
    return await onboard_users.activate_on_signup(okta_user_id=okta_user_id, email=email)


async def test_the_invited_user_with_that_okta_id_becomes_active(pg: None) -> None:
    await _invite(EMAIL)

    assert await _activate()

    # Active and synced, the Okta id untouched, and no portal sign-in claimed.
    assert await _row() == ("active", OKTA_ID, False, "ACTIVE", "synced")


async def test_an_unknown_okta_id_and_email_change_nothing(pg: None) -> None:
    await _invite(EMAIL)
    assert not await _activate("00uSOMEONEELSE", "someone@else.example")
    assert (await _row())[0] == "invited"


async def test_a_different_okta_id_is_not_matched_by_email(pg: None) -> None:
    # The invitation recorded an Okta id: a token for another Okta user must not take the row.
    await _invite(EMAIL)
    assert not await _activate("00uSOMEONEELSE", EMAIL)
    assert (await _row())[0] == "invited"


async def test_the_email_matches_only_when_no_okta_id_was_recorded(pg: None) -> None:
    await _invite(EMAIL, okta_user_id=None)
    assert await _activate("00uNEW", "A@Example.com")
    assert await _row() == ("active", "00uNEW", False, "ACTIVE", "synced")


async def test_a_repeat_is_harmless(pg: None) -> None:
    await _invite(EMAIL)
    assert await _activate()
    assert not await _activate()
    assert (await _row())[0] == "active"


async def test_a_disabled_user_is_not_reactivated(pg: None) -> None:
    await _invite(EMAIL, status="disabled")
    assert not await _activate()
    assert (await _row())[0] == "disabled"


async def test_it_works_without_an_issuer_configured(
    pg: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("OIDC_ISSUER")
    monkeypatch.delenv("OKTA_ISSUER", raising=False)
    await _invite(EMAIL)
    assert await _activate()
    assert await _row() == ("active", OKTA_ID, False, "ACTIVE", "synced")


# ── has_active_account: the sign-in email check ─────────────────────────────────────────────────


async def test_an_active_user_has_an_account_whatever_the_case(pg: None) -> None:
    await _invite(EMAIL, status="active")
    assert await onboard_users.has_active_account("A@Example.COM") is True


@pytest.mark.parametrize("status", ["invited", "disabled"])
async def test_a_user_who_is_not_active_has_no_account(pg: None, status: str) -> None:
    await _invite(EMAIL, status=status)
    assert await onboard_users.has_active_account(EMAIL) is False


async def test_an_unknown_email_has_no_account(pg: None) -> None:
    assert await onboard_users.has_active_account("nobody@example.com") is False
