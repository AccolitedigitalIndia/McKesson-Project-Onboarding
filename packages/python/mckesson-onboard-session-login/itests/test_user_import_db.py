# ruff: noqa: E501
"""The user-import CSV against a real PostgreSQL (`session_login.user_import`).

Skipped unless TEST_DATABASE_URL is set; fixtures are in `login_support.py`. The people it creates
are what PWLOGIN_0002 makes: active users with a tenant, a role and no password.
"""

from __future__ import annotations

import pytest
from login_support import _exec, _scalar, get_sessionmaker

from session_login.backend import SessionCoreBackend
from session_login.user_import import COLUMNS, ImportRejected, import_users, prepare_import

HEADER = ",".join(COLUMNS)
STAFF = "ivy@example.com,Ivy,internal,PS,,onboarding.specialist,,Pet?,Rex,City?,Lisbon"
CONTACT = "sam@example.com,Sam,external,ACME,Acme Co,,true,Car?,Corolla,School?,St Mary"


@pytest.fixture(autouse=True)
async def _the_staff_role(db: None) -> None:
    """The `db` fixture empties the roles; the file names this one."""
    await _exec(
        "INSERT INTO onboard.auth_group (group_name, role_type) "
        "VALUES ('onboarding.specialist', 'internal')"
    )


def _file(*lines: str) -> bytes:
    return ("\n".join((HEADER, *lines)) + "\n").encode()


async def _import(content: bytes):  # type: ignore[no-untyped-def]
    prepared = await prepare_import(content)
    async with get_sessionmaker().begin() as db:
        return await import_users(db, prepared)


async def _count(table: str) -> int:
    return int(await _scalar(f"SELECT count(*) FROM {table}"))


async def test_people_are_created_ready_for_their_first_password(
    db: None, backend: SessionCoreBackend
) -> None:
    result = await _import(_file(STAFF, CONTACT))
    assert (result.created, result.exists) == (2, 0)
    assert [(r.line, r.status) for r in result.rows] == [(2, "created"), (3, "created")]

    assert (
        await _scalar(
            "SELECT t.tenant_code || g.group_name FROM onboard.user_group ug "
            "JOIN onboard.tenant t ON t.uid = ug.tenant_uid "
            "JOIN onboard.auth_group g ON g.uid = ug.group_uid"
        )
        == "PSonboarding.specialist"
    )
    assert (
        await _scalar("SELECT tenant_type FROM onboard.tenant WHERE tenant_code = 'ACME'")
        == "external"
    )
    assert (
        await _scalar("SELECT is_primary AND okta_user_id IS NULL FROM onboard.user_addon_info")
        is True
    )
    assert await _count("onboard.user_credential WHERE password_hash IS NULL") == 2
    stored = await _scalar("SELECT answer_1_hash FROM onboard.user_credential LIMIT 1")
    assert stored.startswith("$argon2id$") and "rex" not in stored.lower()
    assert await _scalar("SELECT dob_hash IS NULL FROM onboard.user_credential LIMIT 1") is True

    # "Ready for the password reset": the person can choose a password with the file's details.
    status = await backend.password_status("ivy@example.com", only_user_type="internal")
    assert (status.exists, status.password_set, status.questions) == (
        True,
        False,
        ("Pet?", "City?"),
    )
    await backend.choose_password(
        "ivy@example.com",
        only_user_type="internal",
        answer_1="rex",
        answer_2="LISBON",
        password="a brand new password",
    )
    status = await backend.password_status("ivy@example.com", only_user_type="internal")
    assert status.password_set is True


async def test_someone_who_exists_is_left_exactly_as_they_are(db: None) -> None:
    await _import(_file(STAFF))
    await _exec("UPDATE onboard.user_credential SET password_hash = 'chosen'")
    again = await _import(_file(STAFF.replace("Ivy", "Changed"), CONTACT))
    assert (again.created, again.exists) == (1, 1)
    assert (
        await _scalar("SELECT display_name FROM onboard.\"user\" WHERE email = 'ivy@example.com'")
        == "Ivy"
    )
    assert (
        await _scalar(
            "SELECT password_hash FROM onboard.user_credential cr JOIN onboard.\"user\" u ON u.uid = cr.user_uid WHERE u.email = 'ivy@example.com'"
        )
        == "chosen"
    )


async def test_one_bad_row_means_nothing_is_written(db: None) -> None:
    new_company = CONTACT.replace(",ACME,Acme Co,", ",ROLLBACK_CO,Rollback Co,")
    bad_role = STAFF.replace("ivy@", "bad@").replace("onboarding.specialist", "no.such.role")
    with pytest.raises(ImportRejected) as e:
        await _import(_file(STAFF, new_company, bad_role))
    assert [(p.line, p.column) for p in e.value.problems] == [(4, "role")]
    assert await _count('onboard."user"') == 0
    assert await _count("onboard.user_credential") == 0
    assert await _count("onboard.tenant WHERE tenant_code = 'ROLLBACK_CO'") == 0


@pytest.mark.parametrize(
    ("line", "column"),
    [
        (STAFF.replace(",PS,", ",ACME,"), "tenant_code"),  # an existing customer tenant for staff
        (STAFF.replace(",PS,", ",NOPE_TENANT,"), "tenant_code"),  # staff need an existing tenant
        (CONTACT.replace(",ACME,", ",PS,"), "tenant_code"),  # an internal tenant for a contact
        (STAFF.replace("onboarding.specialist", "primary"), "role"),  # an external role for staff
    ],
)
async def test_tenant_and_role_must_fit_the_kind_of_person(
    db: None, line: str, column: str
) -> None:
    await _import(_file(CONTACT.replace("sam@", "seed@")))  # makes the customer tenant ACME exist
    with pytest.raises(ImportRejected) as e:
        await _import(_file(line))
    assert column in [p.column for p in e.value.problems]


async def test_the_operator_command_creates_people_in_the_database(
    db: None, tmp_path: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio
    import os

    from session_login.import_cli import main

    path = tmp_path / "users.csv"  # type: ignore[operator]
    path.write_bytes(_file(STAFF, CONTACT))
    monkeypatch.setenv("ENVIRONMENT", "dev")
    monkeypatch.setenv("DATABASE_URL", os.environ["TEST_DATABASE_URL"])
    assert await asyncio.to_thread(main, [str(path)]) == 0
    assert await _count("onboard.user_credential WHERE password_hash IS NULL") == 2
    # Run again: everyone exists, nothing changes.
    assert await asyncio.to_thread(main, [str(path)]) == 0
    assert await _count("onboard.user_credential") == 2
    # A file with a wrong row writes nothing and says so.
    bad = tmp_path / "bad.csv"  # type: ignore[operator]
    bad.write_bytes(_file(STAFF.replace("ivy@example.com", "not-an-email")))
    assert await asyncio.to_thread(main, [str(bad)]) == 1
    assert await _count("onboard.user_credential") == 2
