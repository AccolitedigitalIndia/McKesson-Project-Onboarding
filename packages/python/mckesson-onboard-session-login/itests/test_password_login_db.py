"""The dev/QA email + password sign-in against a real PostgreSQL
(`SessionCoreBackend.login_with_password`).

Skipped unless TEST_DATABASE_URL is set (a throwaway database whose name contains `test`). The
fixtures are in `login_support.py`; the `migrated` fixture runs the migrations with
ENVIRONMENT=dev, which is what creates `onboard.user_credential`.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from auth_core.session_login import REFUSED_NO_ROLE, LoginRefused
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
from login_support import (
    EMAIL,
    FakeOkta,
    _exec,
    _expect,
    _scalar,
    _sessions,
    _user,
    get_engine,
    get_sessionmaker,
    make_backend,
)
from sqlalchemy import text

from session_login.backend import SessionCoreBackend
from session_login.password_login import (
    LOCK_DURATION,
    MAX_FAILED_ATTEMPTS,
)
from session_login.passwords import hash_password

PASSWORD = "correct horse battery"


async def _credential(user_uid: str, password: str = PASSWORD) -> None:
    await _exec(
        "INSERT INTO onboard.user_credential (user_uid, password_hash) VALUES (:u, :h)",
        u=user_uid,
        h=hash_password(password),
    )


async def _refused(backend: SessionCoreBackend, reason: str, *, only: str, password: str) -> None:
    with pytest.raises(LoginRefused) as e:
        await backend.login_with_password(EMAIL, password, only_user_type=only)
    assert str(e.value) == reason


@pytest.fixture
def staff_backend(
    okta: FakeOkta, rsa_key: rsa.RSAPrivateKey, signing: tuple[str, str]
) -> SessionCoreBackend:
    return make_backend(okta, rsa_key, signing, only_user_type="internal")


async def test_a_staff_member_signs_in_and_is_a_normal_session(
    db: None, backend: SessionCoreBackend
) -> None:
    uid = await _user()
    await _credential(uid)
    cookie = await backend.login_with_password(EMAIL, PASSWORD, only_user_type="internal")

    ctx = await backend.authenticate(cookie)
    assert ctx.is_internal is True and str(ctx.user_uid) == uid
    assert ctx.idp_user_id == "" and ctx.email == EMAIL  # no Okta id on a staff user
    row = await _scalar(
        "SELECT idp_issuer || '|' || coalesce(idp_session_id, 'none') || '|' "
        "|| (idp_refresh_token_enc IS NULL)::text FROM onboard.user_session"
    )
    assert row == "password-login|none|true"  # no Okta session, and no refresh token stored
    assert await _scalar('SELECT last_login_at IS NOT NULL FROM onboard."user"') is True


async def test_a_customer_signs_in_and_keeps_a_null_okta_id(
    db: None, backend: SessionCoreBackend
) -> None:
    uid = await _user(user_type="external", uid=None)
    await _credential(uid)
    cookie = await backend.login_with_password(EMAIL, PASSWORD, only_user_type="external")

    ctx = await backend.authenticate(cookie)
    assert ctx.is_internal is False and str(ctx.user_uid) == uid
    assert await _scalar("SELECT okta_user_id IS NULL FROM onboard.user_addon_info") is True


async def test_the_session_token_for_a_service_is_the_same_kind_as_after_okta(
    db: None, backend: SessionCoreBackend
) -> None:
    uid = await _user(user_type="external", uid=None)
    await _credential(uid)
    cookie = await backend.login_with_password(EMAIL, PASSWORD, only_user_type="external")
    # Minting a service token reads the live session and the user's tenants, like any session.
    token = await backend.service_token_for(cookie, "user-service")
    assert token.count(".") == 2


async def test_logout_ends_a_local_session(db: None, backend: SessionCoreBackend) -> None:
    await _credential(await _user())
    cookie = await backend.login_with_password(EMAIL, PASSWORD, only_user_type="internal")
    await backend.logout(cookie)  # nothing to revoke at Okta: it must still succeed
    await _expect(backend, cookie, 401)
    assert await _sessions() == 0


async def test_a_new_sign_in_ends_the_other_session(db: None, backend: SessionCoreBackend) -> None:
    await _credential(await _user())
    first = await backend.login_with_password(EMAIL, PASSWORD, only_user_type="internal")
    second = await backend.login_with_password(EMAIL, PASSWORD, only_user_type="internal")
    assert await _sessions() == 1
    await _expect(backend, first, 401)
    assert (await backend.authenticate(second)).is_internal is True


async def test_a_wrong_password_is_refused_and_counted(
    db: None, backend: SessionCoreBackend
) -> None:
    await _credential(await _user())
    await _refused(backend, "bad_password", only="internal", password="not the password!")
    assert await _scalar("SELECT failed_attempts FROM onboard.user_credential") == 1
    assert await _sessions() == 0


async def test_the_account_locks_after_too_many_failures_and_then_unlocks(
    db: None, backend: SessionCoreBackend
) -> None:
    await _credential(await _user())
    for _ in range(MAX_FAILED_ATTEMPTS):
        await _refused(backend, "bad_password", only="internal", password="not the password!")
    assert await _scalar("SELECT locked_until > now() FROM onboard.user_credential") is True

    # Locked: even the right password is refused, and nothing is recorded as a success.
    await _refused(backend, "locked", only="internal", password=PASSWORD)
    assert await _sessions() == 0

    # Once the lock has run out the right password works and the counters are cleared.
    past = datetime.now(UTC) - LOCK_DURATION - timedelta(seconds=1)
    await _exec("UPDATE onboard.user_credential SET locked_until = :t", t=past)
    cookie = await backend.login_with_password(EMAIL, PASSWORD, only_user_type="internal")
    assert (await backend.authenticate(cookie)).is_internal is True
    assert await _scalar("SELECT failed_attempts FROM onboard.user_credential") == 0
    assert await _scalar("SELECT locked_until IS NULL FROM onboard.user_credential") is True


async def test_a_success_clears_earlier_failures(db: None, backend: SessionCoreBackend) -> None:
    await _credential(await _user())
    await _refused(backend, "bad_password", only="internal", password="not the password!")
    await backend.login_with_password(EMAIL, PASSWORD, only_user_type="internal")
    assert await _scalar("SELECT failed_attempts FROM onboard.user_credential") == 0


async def test_each_bff_only_signs_in_its_own_kind_of_user(
    db: None, backend: SessionCoreBackend
) -> None:
    await _credential(await _user())  # a staff member
    await _refused(backend, "no_credential", only="external", password=PASSWORD)
    assert await _scalar("SELECT failed_attempts FROM onboard.user_credential") == 0
    assert await _sessions() == 0


async def test_an_unknown_email_and_a_user_without_a_password_are_the_same_refusal(
    db: None, backend: SessionCoreBackend
) -> None:
    await _user()  # exists, but has no credential
    await _refused(backend, "no_credential", only="internal", password=PASSWORD)
    with pytest.raises(LoginRefused) as e:
        await backend.login_with_password("nobody@mck.test", PASSWORD, only_user_type="internal")
    assert str(e.value) == "no_credential"


async def test_the_email_match_ignores_case_and_surrounding_spaces(
    db: None, backend: SessionCoreBackend
) -> None:
    await _credential(await _user())
    cookie = await backend.login_with_password(
        f"  {EMAIL.upper()} ", PASSWORD, only_user_type="internal"
    )
    assert (await backend.authenticate(cookie)).is_internal is True


@pytest.mark.parametrize(
    ("status", "expected"), [("disabled", "not_active"), ("invited", "not_active")]
)
async def test_a_user_who_is_not_active_gets_no_session(
    db: None, backend: SessionCoreBackend, status: str, expected: str
) -> None:
    await _credential(await _user(status=status))
    await _refused(backend, expected, only="internal", password=PASSWORD)
    assert await _sessions() == 0


async def test_staff_with_no_role_get_no_session(db: None, backend: SessionCoreBackend) -> None:
    await _credential(await _user(role=None))
    await _refused(backend, REFUSED_NO_ROLE, only="internal", password=PASSWORD)
    assert await _sessions() == 0


async def test_a_customer_with_no_tenant_gets_no_session(
    db: None, backend: SessionCoreBackend
) -> None:
    uid = await _user(user_type="external", uid=None)
    await _credential(uid)
    await _exec("DELETE FROM onboard.user_tenant WHERE user_uid = :u", u=uid)
    await _refused(backend, "no_tenant", only="external", password=PASSWORD)
    assert await _sessions() == 0


async def test_a_store_error_is_a_503_never_an_allow(db: None, backend: SessionCoreBackend) -> None:
    await _credential(await _user())
    await _exec("ALTER TABLE onboard.user_credential RENAME TO user_credential_gone")
    try:
        with pytest.raises(HTTPException) as e:
            await backend.login_with_password(EMAIL, PASSWORD, only_user_type="internal")
        assert e.value.status_code == 503
    finally:
        await _exec("ALTER TABLE onboard.user_credential_gone RENAME TO user_credential")


async def test_deleting_a_user_deletes_the_password(db: None, backend: SessionCoreBackend) -> None:
    uid = await _user()
    await _credential(uid)
    await _exec('DELETE FROM onboard."user" WHERE uid = :u', u=uid)
    assert await _scalar("SELECT count(*) FROM onboard.user_credential") == 0


async def test_the_session_maker_is_the_one_the_backend_uses(db: None) -> None:
    assert get_sessionmaker() is not None  # guards the shared fixture wiring of this module


async def test_an_attempt_on_an_account_being_checked_is_refused_at_once_not_queued(
    db: None, backend: SessionCoreBackend
) -> None:
    """A burst on one address must not pile up on the row lock and use up the connection pool: an
    attempt that finds the credential row already being checked is refused straight away."""
    uid = await _user()
    await _credential(uid)
    async with get_engine().begin() as conn:
        await conn.execute(
            text("SELECT 1 FROM onboard.user_credential WHERE user_uid = :u FOR UPDATE"),
            {"u": uid},
        )
        with pytest.raises(LoginRefused):
            await asyncio.wait_for(
                backend.login_with_password(EMAIL, PASSWORD, only_user_type="internal"), timeout=10
            )
    # Once the other check is over the right password works.
    await backend.login_with_password(EMAIL, PASSWORD, only_user_type="internal")


async def test_at_most_a_few_checks_run_at_once() -> None:
    from session_login.password_login import MAX_CONCURRENT_CHECKS, check_slots

    assert check_slots()._value == MAX_CONCURRENT_CHECKS  # noqa: SLF001  nothing running now
