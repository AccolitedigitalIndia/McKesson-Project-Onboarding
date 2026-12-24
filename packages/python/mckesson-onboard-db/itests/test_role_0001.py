# ruff: noqa: E501
"""Migration ROLE_0001: every role has a type, the role list is final, and no role holds a permission."""

# These tests downgrade and upgrade the shared test database (and restore head afterwards), so they
# need a throwaway database and a serial run; do not run them in parallel.

from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection
from testing.helpers import (
    INTERNAL_TENANT,
    must_fail,
    new_user,
    scalar,
)

INTERNAL = {
    "onboarding.specialist",
    "onboarding.team_lead",
    "credit.specialist",
    "mdm.specialist",
    "gpo.specialist",
    "bd.sales_ae",  # created as sales.account_manager, renamed by ROLE_0004
    "customer_success.specialist",
    "technology.specialist",
    "portal.admin",
    # added by TASK_0001: a team lead for every department but onboarding (it already had one)
    "credit.team_lead",
    "mdm.team_lead",
    "gpo.team_lead",
    "technology.team_lead",
    "customer_success.team_lead",
}
EXTERNAL = {
    "primary",
    "secondary",
    "external.licensing_compliance",  # WFV22_0001
    "external.accounts_payable",  # WFV22_0001
    # WF24_0001: the people who may sign a packet
    "external.business_operations",
    "external.credit_signatory",
    "external.gpo_signatory",
}
REMOVED = ("onboarding.reviewer", "onboarding.viewer")


async def _types(conn: AsyncConnection) -> dict[str, str]:
    rows = await conn.execute(text("SELECT group_name, role_type FROM onboard.auth_group"))
    return {name: role_type for name, role_type in rows}


async def test_the_role_list_is_final_and_every_role_has_its_type(conn: AsyncConnection) -> None:
    assert await _types(conn) == {
        **dict.fromkeys(INTERNAL, "internal"),
        **dict.fromkeys(EXTERNAL, "external"),
    }


async def test_the_roles_left_out_of_the_list_are_gone(conn: AsyncConnection) -> None:
    for role in REMOVED:
        assert (
            await scalar(
                conn, "SELECT count(*) FROM onboard.auth_group WHERE group_name = :g", g=role
            )
            == 0
        )


# ROLE_0003 (it takes back what ROLE_0002 mapped), CCD_0002 (case.release for Sales),
# ROLE_0005 (the two onboarding roles), PERM_0002 (case.hold and case.cancel for the team lead) and
# WF24_0001 (the five other customer roles, besides primary and secondary).
_MAPPED_SINCE = (
    "('primary', 'secondary', 'onboarding.specialist', 'onboarding.team_lead', 'bd.sales_ae', 'credit.team_lead', 'mdm.team_lead', 'gpo.team_lead', "
    "'technology.team_lead', 'customer_success.team_lead', 'credit.specialist', 'mdm.specialist', "
    "'gpo.specialist', 'technology.specialist', 'customer_success.specialist', "
    "'external.licensing_compliance', 'external.accounts_payable', 'external.business_operations', "
    "'external.credit_signatory', 'external.gpo_signatory')"
)
_OTHER_MAPPINGS = (
    "SELECT count(*) FROM onboard.auth_group_permission gp JOIN onboard.auth_group g "
    f"ON g.uid = gp.group_uid WHERE g.group_name NOT IN {_MAPPED_SINCE}"
)


async def test_no_other_role_holds_a_permission_but_the_permissions_remain(
    conn: AsyncConnection,
) -> None:
    """ROLE_0001 emptied every role; only the customer roles (ROLE_0003), Sales (CCD_0002), the
    department roles (TASK_0001) and the Onboarding Team Lead (ROLE_0005, PERM_0002) hold anything
    since."""
    assert await scalar(conn, _OTHER_MAPPINGS) == 0
    assert await scalar(conn, "SELECT count(*) FROM onboard.auth_permission") != 0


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


@pytest.mark.parametrize("role", sorted(INTERNAL | EXTERNAL))
async def test_each_listed_role_exists_once(conn: AsyncConnection, role: str) -> None:
    assert (
        await scalar(conn, "SELECT count(*) FROM onboard.auth_group WHERE group_name = :g", g=role)
        == 1
    )


async def test_an_external_role_cannot_be_given_to_staff(conn: AsyncConnection) -> None:
    user = await new_user(conn, "internal", INTERNAL_TENANT, "staff-ext@example.com")
    await must_fail(
        conn,
        "INSERT INTO onboard.user_group (user_uid, group_uid, tenant_uid) "
        "SELECT :u, uid, :t FROM onboard.auth_group WHERE group_name = 'primary'",
        "user_group_role_fk",
        u=user,
        t=INTERNAL_TENANT,
    )


async def test_an_internal_role_can_be_given_to_staff(conn: AsyncConnection) -> None:
    user = await new_user(conn, "internal", INTERNAL_TENANT, "staff-int@example.com")
    await conn.execute(
        text(
            "INSERT INTO onboard.user_group (user_uid, group_uid, tenant_uid) "
            "SELECT :u, uid, :t FROM onboard.auth_group WHERE group_name = 'credit.specialist'"
        ),
        {"u": user, "t": INTERNAL_TENANT},
    )
    assert (
        await scalar(conn, "SELECT count(*) FROM onboard.user_group WHERE user_uid = :u", u=user)
        == 1
    )


async def test_the_type_of_a_role_that_someone_holds_cannot_change(conn: AsyncConnection) -> None:
    user = await new_user(conn, "internal", INTERNAL_TENANT, "staff-hold@example.com")
    await conn.execute(
        text(
            "INSERT INTO onboard.user_group (user_uid, group_uid, tenant_uid) "
            "SELECT :u, uid, :t FROM onboard.auth_group WHERE group_name = 'credit.specialist'"
        ),
        {"u": user, "t": INTERNAL_TENANT},
    )
    await must_fail(
        conn,
        "UPDATE onboard.auth_group SET role_type = 'external' WHERE group_name = 'credit.specialist'",
        "user_group_role_fk",
    )
    # a role nobody holds can change type
    await conn.execute(
        text(
            "UPDATE onboard.auth_group SET role_type = 'external' WHERE group_name = 'gpo.specialist'"
        )
    )


