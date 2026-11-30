"""Matching a sign-in to an `onboard.user` row (real PostgreSQL).

External users carry their Okta id on `user_addon_info.okta_user_id`; staff have none and are
matched by their (unique) internal email. Skipped unless TEST_DATABASE_URL is set; same
throwaway-database rules as test_first_signin_activation.py.
"""

from __future__ import annotations

import os
import uuid

import pytest
from session_core.sessions import UserRef
from sqlalchemy import text

from session_login.user_lookup import (
    UserIdentity,
    find_login_user,
    identity_for,
    record_login,
)
from tests.engine import get_engine, get_sessionmaker

pytestmark = pytest.mark.skipif(
    not os.getenv("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set"
)

UNASSIGNED = "00000000-0000-0000-0000-000000000002"  # a reserved external tenant
MCKESSON = "00000000-0000-0000-0000-000000000001"  # the reserved internal tenant


async def _user(
    email: str,
    *,
    user_type: str = "external",
    status: str = "active",
    okta_user_id: str | None = None,
) -> str:
    async with get_engine().begin() as conn:
        uid = (
            await conn.execute(
                text(
                    'INSERT INTO onboard."user" (user_type, email, display_name, status) '
                    "VALUES (:t, :e, 'Test User', :s) RETURNING uid"
                ),
                {"t": user_type, "e": email, "s": status},
            )
        ).scalar_one()
        await conn.execute(
            text("INSERT INTO onboard.user_tenant (user_uid, tenant_uid) VALUES (:u, :t)"),
            {"u": uid, "t": UNASSIGNED if user_type == "external" else MCKESSON},
        )
        if user_type == "external":
            await conn.execute(
                text(
                    "INSERT INTO onboard.user_addon_info (user_uid, okta_login, okta_user_id) "
                    "VALUES (:u, :e, :o)"
                ),
                {"u": uid, "e": email, "o": okta_user_id},
            )
    return str(uid)


async def _find(okta_user_id: str, email: str | None) -> UserRef | None:
    async with get_sessionmaker()() as session, session.begin():
        return await find_login_user(session, okta_user_id=okta_user_id, email=email)


async def _okta_id(uid: str) -> str | None:
    async with get_engine().connect() as conn:
        value = (
            await conn.execute(
                text("SELECT okta_user_id FROM onboard.user_addon_info WHERE user_uid = :u"),
                {"u": uid},
            )
        ).scalar()
    return None if value is None else str(value)


async def _row(uid: str) -> tuple[str, bool]:
    async with get_engine().connect() as conn:
        r = (
            await conn.execute(
                text('SELECT status, last_login_at IS NOT NULL FROM onboard."user" WHERE uid = :u'),
                {"u": uid},
            )
        ).one()
    return r[0], r[1]


async def test_an_external_user_is_found_by_their_okta_id_without_stamping_a_login(
    pg: None,
) -> None:
    uid = await _user("a@clinic.test", okta_user_id="00u1")
    user = await _find("00u1", None)
    assert user is not None and str(user.uid) == uid and user.status == "active"
    # Finding someone is not signing them in: a refused sign-in must leave no last_login_at.
    assert (await _row(uid))[1] is False


async def test_record_login_stamps_the_last_sign_in(pg: None) -> None:
    uid = await _user("a@clinic.test", okta_user_id="00u1")
    async with get_sessionmaker().begin() as db:
        await record_login(db, uuid.UUID(uid))
    assert (await _row(uid))[1] is True


async def test_an_invited_user_is_found_but_a_sign_in_never_activates_them(
    pg: None,
) -> None:
    uid = await _user("a@clinic.test", status="invited", okta_user_id="00u1")
    user = await _find("00u1", "a@clinic.test")
    assert user is not None and user.status == "invited"  # session-core refuses them (NotActive)
    assert (await _row(uid))[0] == "invited"  # only the Okta event hook activates


async def test_an_invited_user_is_not_matched_by_email_nor_given_an_okta_id(
    pg: None,
) -> None:
    uid = await _user("a@clinic.test", status="invited")  # no Okta id recorded yet
    assert await _find("00u9", "a@clinic.test") is None
    assert await _okta_id(uid) is None


async def test_a_disabled_user_is_returned_with_its_status(pg: None) -> None:
    await _user("a@clinic.test", status="disabled", okta_user_id="00u1")
    user = await _find("00u1", None)
    assert user is not None and user.status == "disabled"  # the caller refuses, not the lookup


async def test_first_sign_in_by_email_records_the_okta_id(pg: None) -> None:
    uid = await _user("Dr@Clinic.test")  # active, no Okta id yet
    user = await _find("00u9", "dr@clinic.test")  # case-insensitive
    assert user is not None and str(user.uid) == uid and user.status == "active"
    assert await _okta_id(uid) == "00u9"
    again = await _find("00u9", None)  # next time the id is enough
    assert again is not None and str(again.uid) == uid


async def test_a_staff_member_is_matched_by_their_email_and_nothing_is_recorded(
    pg: None,
) -> None:
    uid = await _user("staff@mck.test", user_type="internal")
    user = await _find("00u7", "STAFF@mck.test")
    assert user is not None and user.user_type == "internal" and str(user.uid) == uid
    assert (await _row(uid))[1] is False  # finding is not signing in
    assert await _okta_id(uid) is None  # staff have no Okta id on the user
    assert await _find("00u7", None) is None  # without the email there is nothing to match


async def test_a_customer_whose_okta_id_cannot_be_recorded_is_not_matched(
    pg: None,
) -> None:
    uid = await _user("dr@clinic.test")
    async with get_engine().begin() as conn:  # no add-on row: there is nowhere to record the id
        await conn.execute(
            text("DELETE FROM onboard.user_addon_info WHERE user_uid = :u"), {"u": uid}
        )

    assert await _find("00u9", "dr@clinic.test") is None  # never a session for an unrecorded link


async def test_unknown_identity_returns_none(pg: None) -> None:
    assert await _find("00u404", "nobody@clinic.test") is None
    assert await _find("00u404", None) is None


async def test_an_address_shared_by_a_customer_and_a_staff_member_is_never_guessed(
    pg: None,
) -> None:
    # The schema forbids two external users with one address; an external and an internal one
    # can share it, and a sign-in must not pick between them.
    a = await _user("shared@clinic.test")
    b = await _user("shared@clinic.test", user_type="internal")
    assert await _find("00u5", "shared@clinic.test") is None
    assert await _okta_id(a) is None
    assert (await _row(b))[1] is False


async def test_an_address_already_linked_to_another_okta_id_is_not_taken(
    pg: None,
) -> None:
    uid = await _user("a@clinic.test", okta_user_id="00u1")
    assert await _find("00u2", "a@clinic.test") is None
    assert await _okta_id(uid) == "00u1"


async def test_identity_for_returns_the_okta_id_email_and_name(pg: None) -> None:
    uid = await _user("a@clinic.test", okta_user_id="00u1")
    staff = await _user("staff@mck.test", user_type="internal")
    async with get_sessionmaker()() as session:
        customer = await identity_for(session, uuid.UUID(uid))
        member = await identity_for(session, uuid.UUID(staff))
    assert customer == UserIdentity("00u1", "a@clinic.test", "Test User")
    assert member == UserIdentity("", "staff@mck.test", "Test User")  # staff: no Okta id


async def _find_only(okta_user_id: str, email: str | None, only: str) -> UserRef | None:
    async with get_sessionmaker()() as session, session.begin():
        return await find_login_user(
            session, okta_user_id=okta_user_id, email=email, only_user_type=only
        )


async def test_only_internal_finds_the_staff_member_among_two_rows_sharing_an_address(
    pg: None,
) -> None:
    """The address is shared with a customer: unrestricted it is ambiguous, restricted it is the
    staff row, and the customer's row is left alone (no Okta id recorded on it)."""
    staff = await _user("shared@mck.test", user_type="internal")
    customer = await _user("shared@mck.test")
    assert await _find("00u9", "shared@mck.test") is None
    user = await _find_only("00u9", "shared@mck.test", "internal")
    assert user is not None and str(user.uid) == staff
    assert await _okta_id(customer) is None


async def test_only_internal_never_matches_a_customer_and_records_nothing_on_them(
    pg: None,
) -> None:
    uid = await _user("a@clinic.test")
    assert await _find_only("00u1", "a@clinic.test", "internal") is None
    assert await _okta_id(uid) is None  # the first-sign-in link was not made


async def test_only_internal_does_not_match_a_customer_by_their_okta_id(pg: None) -> None:
    await _user("a@clinic.test", okta_user_id="00u1")
    assert await _find_only("00u1", None, "internal") is None
    assert await _find("00u1", None) is not None  # unrestricted, they are found
