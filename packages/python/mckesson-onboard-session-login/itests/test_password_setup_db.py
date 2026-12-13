"""First-time password set-up (date of birth + two answers) against a real PostgreSQL.

Skipped unless TEST_DATABASE_URL is set; fixtures are in `login_support.py` (see
test_password_login_db.py). The user rows have no password: they are what PWLOGIN_0002 creates.
"""

from __future__ import annotations

import pytest
from auth_core.session_login import LoginRefused
from login_support import EMAIL, _exec, _scalar, _user

from session_login.backend import SessionCoreBackend
from session_login.password_login import MAX_FAILED_ATTEMPTS
from session_login.passwords import (
    PasswordRefused,
    hash_secret,
    normalise_answer,
    normalise_dob,
)

PASSWORD = "a brand new password"
DETAILS = {"dob": "1990-04-02", "answer_1": "Rex", "answer_2": "Lisbon"}


async def _pending(user_uid: str) -> None:
    """A credential row with no password, as PWLOGIN_0002 makes it."""
    await _exec(
        "INSERT INTO onboard.user_credential (user_uid, dob_hash, question_1, answer_1_hash, "
        "question_2, answer_2_hash) VALUES (:u, :d, 'First pet?', :a1, 'First city?', :a2)",
        u=user_uid,
        d=hash_secret(normalise_dob("1990-04-02")),
        a1=hash_secret(normalise_answer("rex")),
        a2=hash_secret(normalise_answer("lisbon")),
    )


async def _set(backend: SessionCoreBackend, reason: str | None = None, **change: str) -> None:
    body = {**DETAILS, "password": PASSWORD, **change}
    if reason is None:
        await backend.choose_password(EMAIL, only_user_type="internal", **body)
        return
    with pytest.raises(LoginRefused) as e:
        await backend.choose_password(EMAIL, only_user_type="internal", **body)
    assert str(e.value) == reason


async def test_status_gives_the_questions_until_a_password_is_set(
    db: None, backend: SessionCoreBackend
) -> None:
    await _pending(await _user())
    status = await backend.password_status(EMAIL, only_user_type="internal")
    assert status.exists is True and status.password_set is False
    assert status.questions == ("First pet?", "First city?")

    await _set(backend)
    status = await backend.password_status(EMAIL, only_user_type="internal")
    assert status.exists and status.password_set is True and status.questions is None


async def test_an_unknown_address_is_reported_as_not_existing(
    db: None, backend: SessionCoreBackend
) -> None:
    status = await backend.password_status("nobody@example.com", only_user_type="internal")
    assert (status.exists, status.password_set, status.questions) == (False, False, None)
    await _set(backend, "no_credential")  # and setting a password for it is refused


async def test_the_right_details_set_a_password_that_then_signs_in(
    db: None, backend: SessionCoreBackend
) -> None:
    uid = await _user()
    await _pending(uid)
    with pytest.raises(LoginRefused):  # no password yet: the sign-in refuses
        await backend.login_with_password(EMAIL, PASSWORD, only_user_type="internal")

    await _set(backend, dob=" 1990-04-02 ", answer_1="  REX ", answer_2="lisbon")  # normalised
    stored = await _scalar("SELECT password_hash FROM onboard.user_credential")
    assert stored.startswith("$argon2id$") and PASSWORD not in stored

    cookie = await backend.login_with_password(EMAIL, PASSWORD, only_user_type="internal")
    ctx = await backend.authenticate(cookie)
    assert str(ctx.user_uid) == uid


async def test_it_works_once_only(db: None, backend: SessionCoreBackend) -> None:
    await _pending(await _user())
    await _set(backend)
    await _set(backend, "already_set", password="another password!")
    # the first password still works, the second never did
    await backend.login_with_password(EMAIL, PASSWORD, only_user_type="internal")
    with pytest.raises(LoginRefused):
        await backend.login_with_password(EMAIL, "another password!", only_user_type="internal")


@pytest.mark.parametrize(
    "wrong",
    [
        {"dob": "1990-04-03"},
        {"dob": "not a date"},
        {"answer_1": "max"},
        {"answer_2": "porto"},
        {"answer_1": "max", "answer_2": "porto", "dob": "2000-01-01"},
    ],
)
async def test_any_wrong_detail_is_refused_and_sets_nothing(
    db: None, backend: SessionCoreBackend, wrong: dict[str, str]
) -> None:
    await _pending(await _user())
    await _set(backend, "bad_details", **wrong)
    assert await _scalar("SELECT password_hash IS NULL FROM onboard.user_credential") is True
    assert await _scalar("SELECT setup_failed_attempts FROM onboard.user_credential") == 1


async def test_repeated_wrong_details_lock_the_set_up_even_for_the_right_ones(
    db: None, backend: SessionCoreBackend
) -> None:
    await _pending(await _user())
    for _ in range(MAX_FAILED_ATTEMPTS):
        await _set(backend, "bad_details", answer_1="max")
    await _set(backend, "locked")  # the right details, still locked
    assert await _scalar("SELECT setup_locked_until > now() FROM onboard.user_credential") is True
    assert await _scalar("SELECT password_hash IS NULL FROM onboard.user_credential") is True

    await _exec("UPDATE onboard.user_credential SET setup_locked_until = now() - interval '1 s'")
    await _set(backend)  # the lock has run out
    assert await _scalar("SELECT password_hash IS NOT NULL FROM onboard.user_credential") is True


async def test_a_good_set_up_clears_the_counters(db: None, backend: SessionCoreBackend) -> None:
    await _pending(await _user())
    await _set(backend, "bad_details", answer_2="porto")
    await _set(backend)
    assert await _scalar("SELECT setup_failed_attempts FROM onboard.user_credential") == 0


async def test_a_weak_password_is_refused_before_anything_is_checked(
    db: None, backend: SessionCoreBackend
) -> None:
    await _pending(await _user())
    with pytest.raises(PasswordRefused):
        await backend.choose_password(
            EMAIL, only_user_type="internal", **DETAILS, password="short"
        )
    assert await _scalar("SELECT setup_failed_attempts FROM onboard.user_credential") == 0


async def test_the_other_user_type_cannot_set_it_up(db: None, backend: SessionCoreBackend) -> None:
    await _pending(await _user())  # a staff user
    with pytest.raises(LoginRefused) as e:
        await backend.choose_password(
            EMAIL, only_user_type="external", **DETAILS, password=PASSWORD
        )
    assert str(e.value) == "no_credential"
