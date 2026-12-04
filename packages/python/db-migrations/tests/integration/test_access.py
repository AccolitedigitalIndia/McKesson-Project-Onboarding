"""load_permission_codes: the one shared query that turns a user into permission codes."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from mckesson_db.access import load_permission_codes
from mckesson_db.constants import INTERNAL_TENANT_UID
from mckesson_db.permission_matrix import ROLES
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from tests.helpers import new_tenant, new_user, scalar

INTERNAL_TENANT = str(INTERNAL_TENANT_UID)


@pytest_asyncio.fixture
async def session(conn: AsyncConnection) -> AsyncIterator[AsyncSession]:
    async with AsyncSession(
        bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False
    ) as s:
        yield s


async def staff_with_roles(conn: AsyncConnection, *roles: str, email: str = "s@example.com") -> str:
    uid = await new_user(conn, "internal", INTERNAL_TENANT, email)
    for role in roles:
        await conn.execute(
            text(
                "INSERT INTO onboard.user_group (user_uid, group_uid, tenant_uid) "
                "SELECT :u, uid, :t FROM onboard.auth_group WHERE group_name = :g"
            ),
            {"u": uid, "t": INTERNAL_TENANT, "g": role},
        )
    return uid


async def codes(session: AsyncSession, uid: str, user_type: str) -> frozenset[str]:
    return await load_permission_codes(session, uuid.UUID(uid), user_type)


@pytest.mark.parametrize("role", sorted(r for r in ROLES if r not in ("primary", "secondary")))
async def test_staff_codes_match_matrix_for_each_role(
    conn: AsyncConnection, session: AsyncSession, role: str
) -> None:
    uid = await staff_with_roles(conn, role)
    held = await codes(session, uid, "internal")
    if role == "portal.admin":  # keeps what migration 0008 gave it, on top of the matrix
        assert ROLES[role] <= held
    else:
        assert held == ROLES[role]


async def test_union_of_roles(conn: AsyncConnection, session: AsyncSession) -> None:
    uid = await staff_with_roles(conn, "credit.specialist", "onboarding.specialist")
    assert await codes(session, uid, "internal") == (
        ROLES["credit.specialist"] | ROLES["onboarding.specialist"]
    )


async def test_inactive_role_grants_nothing(conn: AsyncConnection, session: AsyncSession) -> None:
    uid = await staff_with_roles(conn, "credit.specialist", "onboarding.specialist")
    await conn.execute(
        text(
            "UPDATE onboard.auth_group SET is_active = false WHERE group_name = 'credit.specialist'"
        )
    )
    assert await codes(session, uid, "internal") == ROLES["onboarding.specialist"]
    await conn.execute(
        text("UPDATE onboard.auth_permission SET is_active = false WHERE code = 'queue.view_own'")
    )
    assert "queue.view_own" not in await codes(session, uid, "internal")


async def test_external_primary_and_secondary_get_wizard_access(
    conn: AsyncConnection, session: AsyncSession
) -> None:
    tenant = await new_tenant(conn)
    for email, is_primary, role in (
        ("p@example.com", True, "primary"),
        ("s@example.com", False, "secondary"),
    ):
        uid = await new_user(conn, "external", tenant, email)
        await conn.execute(
            text(
                "INSERT INTO onboard.user_addon_info (user_uid, okta_login, is_primary) "
                "VALUES (:u, :e, :p)"
            ),
            {"u": uid, "e": email, "p": is_primary},
        )
        assert await codes(session, uid, "external") == ROLES[role]
    for role in ("primary", "secondary"):
        active_groups = await scalar(
            conn,
            f"SELECT count(*) FROM onboard.auth_group WHERE group_name = '{role}' AND is_active",
        )
        assert active_groups == 1


async def test_an_external_user_with_no_addon_info_has_no_permission(
    conn: AsyncConnection, session: AsyncSession
) -> None:
    tenant = await new_tenant(conn)
    uid = await new_user(conn, "external", tenant, "n@example.com")  # no user_addon_info row
    assert await codes(session, uid, "external") == frozenset()


async def test_unknown_user_returns_empty(session: AsyncSession) -> None:
    assert await load_permission_codes(session, uuid.uuid4(), "internal") == frozenset()
    assert await load_permission_codes(session, uuid.uuid4(), "external") == frozenset()
