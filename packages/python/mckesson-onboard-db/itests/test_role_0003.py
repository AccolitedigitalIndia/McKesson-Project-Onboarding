"""Migration ROLE_0003: the customer roles hold access.send_invitation (was wizard.access)."""

from __future__ import annotations

from mckesson_db.permission_matrix import ROLES
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine
from testing.helpers import alembic, column, scalar

CUSTOMER = ("primary", "secondary")
# 241224-04-WF_ReleaseV2.4 maps more permissions to the customer roles and adds three more roles;
# this file keeps checking only what ROLE_0003 owns (access.send_invitation on primary, secondary).
EXTERNAL_PERSONAS = (
    "external.licensing_compliance",
    "external.accounts_payable",
    "external.business_operations",
    "external.credit_signatory",
    "external.gpo_signatory",
)
# The staff roles as ROLE_0002 and ROLE_0003 knew them; ROLE_0004 renamed sales.account_manager.
STAFF = ("sales.account_manager", "customer_success.specialist", "technology.specialist")
RENAMED = {"sales.account_manager": "bd.sales_ae"}
# What a staff role holds at head: only what CCD_0002 (after ROLE_0003) gave Sales.
TEAM_LEADS = (
    "credit.team_lead",
    "mdm.team_lead",
    "gpo.team_lead",
    "technology.team_lead",
    "customer_success.team_lead",
)  # TASK_0001 maps four permissions to each
DEPARTMENT_SPECIALISTS = (
    "credit.specialist",
    "mdm.specialist",
    "gpo.specialist",
    "technology.specialist",
    "customer_success.specialist",
)  # TASK_0001 maps queue.view_own and signoff.business_unit to each
# CCD_0002 gave Sales case.release; SALES_0001 adds the queue and the sign-off
AT_HEAD = {"bd.sales_ae": ["case.release", "queue.view_own", "signoff.business_unit"]}
# ROLE_0005 maps the two onboarding roles
ONBOARDING = ("onboarding.specialist", "onboarding.team_lead")
_CODES_OF_ROLE = (
    "SELECT p.code FROM onboard.auth_permission p "
    "JOIN onboard.auth_group_permission gp ON gp.permission_uid = p.uid "
    "JOIN onboard.auth_group g ON g.uid = gp.group_uid WHERE g.group_name = :g"
)


async def test_the_customer_roles_hold_what_the_matrix_says(conn: AsyncConnection) -> None:
    for role in CUSTOMER:
        assert ROLES[role] == {"access.send_invitation"}
        assert "access.send_invitation" in set(await column(conn, _CODES_OF_ROLE, g=role))


async def test_the_permission_is_renamed_not_duplicated(conn: AsyncConnection) -> None:
    codes = await column(
        conn,
        "SELECT code FROM onboard.auth_permission WHERE code IN "
        "('wizard.access', 'access.send_invitation')",
    )
    assert codes == ["access.send_invitation"]


async def test_no_other_role_holds_a_permission(conn: AsyncConnection) -> None:
    """The three staff roles of ROLE_0002 hold nothing any more: only the customer roles do, and
    Sales holds case.release, which CCD_0002 gave it after this migration."""
    others = await scalar(
        conn,
        "SELECT count(*) FROM onboard.auth_group_permission gp JOIN onboard.auth_group g "
        "ON g.uid = gp.group_uid WHERE g.group_name <> ALL(:skip)",
        skip=[
            *CUSTOMER,
            *EXTERNAL_PERSONAS,
            *AT_HEAD,
            *ONBOARDING,
            *TEAM_LEADS,
            *DEPARTMENT_SPECIALISTS,
        ],
    )
    assert others == 0
    for role, codes in AT_HEAD.items():
        assert sorted(await column(conn, _CODES_OF_ROLE, g=role)) == sorted(codes), role


async def test_downgrading_gives_the_staff_roles_their_set_back_and_upgrading_takes_it_away(
    engine: AsyncEngine,
) -> None:
    try:
        alembic("downgrade", "ROLE_0002")
        async with engine.connect() as c:
            # the permission has its old name back, held by no one
            assert await column(
                c,
                "SELECT code FROM onboard.auth_permission WHERE code IN "
                "('wizard.access', 'access.send_invitation')",
            ) == ["wizard.access"]
            for role in CUSTOMER:
                assert await column(c, _CODES_OF_ROLE, g=role) == []
            for role in STAFF:
                expected = ROLES[RENAMED.get(role, role)] - {"case.release"}  # CCD_0002's
                assert set(await column(c, _CODES_OF_ROLE, g=role)) == expected, role
    finally:
        alembic("upgrade", "head")
    async with engine.connect() as c:
        for role in CUSTOMER:
            assert ROLES[role] <= set(await column(c, _CODES_OF_ROLE, g=role))
        for role in STAFF:
            now = RENAMED.get(role, role)
            codes = await column(c, _CODES_OF_ROLE, g=now)
            if now in DEPARTMENT_SPECIALISTS:  # TASK_0001
                assert set(codes) == {"queue.view_own", "signoff.business_unit"}, now
            else:
                assert sorted(codes) == sorted(AT_HEAD.get(now, [])), (
                    now
                )  # row order is not defined


async def test_a_mapping_added_since_is_not_touched(engine: AsyncEngine) -> None:
    """Only ROLE_0002's own mappings are taken back, not any other mapping on those roles."""
    try:
        alembic("downgrade", "ROLE_0002")
        async with engine.begin() as c:
            await c.execute(
                text(
                    "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
                    "SELECT g.uid, p.uid FROM onboard.auth_group g, onboard.auth_permission p "
                    "WHERE g.group_name = 'sales.account_manager' AND p.code = 'roles.manage'"
                )
            )
    finally:
        alembic("upgrade", "head")
    async with engine.begin() as c:
        try:
            # Under its name at head (ROLE_0004), next to what CCD_0002 gave it.
            assert sorted(map(str, await column(c, _CODES_OF_ROLE, g="bd.sales_ae"))) == [
                "case.release",
                "queue.view_own",
                "roles.manage",
                "signoff.business_unit",
            ]
        finally:  # the database is shared: remove only the mapping this test added
            await c.execute(
                text(
                    "DELETE FROM onboard.auth_group_permission WHERE group_uid IN "
                    "(SELECT uid FROM onboard.auth_group WHERE group_name = 'bd.sales_ae') "
                    "AND permission_uid IN "
                    "(SELECT uid FROM onboard.auth_permission WHERE code = 'roles.manage')"
                )
            )
