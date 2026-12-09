# ruff: noqa: E501
"""Migration ROLE_0001: every role has a type, the role list is final, and no role holds a permission."""

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from tests.helpers import alembic, column, must_fail, scalar

INTERNAL = {
    "onboarding.specialist",
    "onboarding.team_lead",
    "credit.specialist",
    "mdm.specialist",
    "gpo.specialist",
    "sales.account_manager",
    "customer_success.specialist",
    "technology.specialist",
    "portal.admin",
}
EXTERNAL = {"primary", "secondary"}
REMOVED = ("credit.team_lead", "onboarding.reviewer", "onboarding.viewer")


async def _types(conn: AsyncConnection) -> dict[str, str]:
    rows = await conn.execute(
        text("SELECT group_name, role_type FROM onboard.auth_group")
    )
    return {name: role_type for name, role_type in rows}


async def test_the_role_list_is_final_and_every_role_has_its_type(conn: AsyncConnection) -> None:
    assert await _types(conn) == {**dict.fromkeys(INTERNAL, "internal"), **dict.fromkeys(EXTERNAL, "external")}


async def test_the_roles_left_out_of_the_list_are_gone(conn: AsyncConnection) -> None:
    for role in REMOVED:
        assert await scalar(conn, "SELECT count(*) FROM onboard.auth_group WHERE group_name = :g", g=role) == 0


async def test_no_role_holds_a_permission_but_the_permissions_remain(conn: AsyncConnection) -> None:
    assert await scalar(conn, "SELECT count(*) FROM onboard.auth_group_permission") == 0
    assert await scalar(conn, "SELECT count(*) FROM onboard.auth_permission") > 0


async def test_every_role_is_active(conn: AsyncConnection) -> None:
    assert await scalar(conn, "SELECT count(*) FROM onboard.auth_group WHERE NOT is_active") == 0


async def test_a_role_must_have_a_type(conn: AsyncConnection) -> None:
    await must_fail(
        conn, "INSERT INTO onboard.auth_group (group_name) VALUES ('typeless')", "role_type"
    )


async def test_a_role_type_must_be_internal_or_external(conn: AsyncConnection) -> None:
    await must_fail(
        conn,
        "INSERT INTO onboard.auth_group (group_name, role_type) VALUES ('odd', 'neither')",
        "auth_group_role_type_ck",
    )


async def test_the_column_is_not_null(conn: AsyncConnection) -> None:
    assert (
        await scalar(
            conn,
            "SELECT is_nullable FROM information_schema.columns "
            "WHERE table_schema = 'onboard' AND table_name = 'auth_group' AND column_name = 'role_type'",
        )
        == "NO"
    )


async def test_downgrading_drops_the_column_and_the_new_roles(engine: AsyncEngine) -> None:
    alembic("downgrade", "OKTA_0002")
    try:
        async with engine.connect() as c:
            assert (
                await column(
                    c,
                    "SELECT column_name FROM information_schema.columns "
                    "WHERE table_schema = 'onboard' AND table_name = 'auth_group' AND column_name = 'role_type'",
                )
                == []
            )
            for role in ("sales.account_manager", "customer_success.specialist", "technology.specialist"):
                assert await scalar(c, "SELECT count(*) FROM onboard.auth_group WHERE group_name = :g", g=role) == 0
    finally:
        alembic("upgrade", "head")


@pytest.mark.parametrize("role", sorted(INTERNAL | EXTERNAL))
async def test_each_listed_role_exists_once(conn: AsyncConnection, role: str) -> None:
    assert await scalar(conn, "SELECT count(*) FROM onboard.auth_group WHERE group_name = :g", g=role) == 1
