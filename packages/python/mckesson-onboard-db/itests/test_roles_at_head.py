"""The permissions of every role at head, in one list.

The migrations (ROLE_0001 to ROLE_0005, CCD_0002, SALES_0001, TASK_0001, WFV22_0001, PWLOGIN_0002,
WFRUNNER_0001) each add or take back a few mappings, and the other tests check one of them at a
time. This one states the result for all 21 roles of the test database, so a mapping that changes
(or a role that appears) without this list changing fails here.

The test database is migrated with ``PWLOGIN_SEED=off`` (the tests need empty tables), which skips
what only dev, QA and local get: PWLOGIN_0002 gives ``portal.admin`` its nine permissions, and
WFRUNNER_0001 creates ``system.wf_runner`` with ``wf_runner.access``. So here ``portal.admin`` holds
nothing and ``system.wf_runner`` does not exist; ``test_wfrunner_0001.py`` covers that role.

The list is built from the Release 1 permissions sheet and the migrations; the matrix is still
pending sign-off by the function leads, so change it here when they decide.
"""

from __future__ import annotations

import pytest
from sqlalchemy.ext.asyncio import AsyncConnection
from testing.helpers import column

_LEAD = {"queue.view_own", "queue.view_team", "task.reassign", "signoff.business_unit"}
_SPECIALIST = {"queue.view_own", "signoff.business_unit"}
_ONBOARDING_SPECIALIST = {
    "queue.view_own",
    "document.review",
    "envelope.void_request",
    "invitation.resend",
}

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "onboarding.specialist": _ONBOARDING_SPECIALIST,
    "onboarding.team_lead": _ONBOARDING_SPECIALIST
    | {
        "queue.view_team",
        "task.reassign",
        "envelope.void_approve",
        "validation.override",
        "case.view_cross_team",
        "case.view_all_in_tenant",  # ROLE_0005: VIS_0001 skipped the then-empty role
        "case.hold",  # PERM_0002
        "case.cancel",  # PERM_0002
    },
    "credit.specialist": _SPECIALIST,
    "credit.team_lead": _LEAD | {"validation.override", "case.view_cross_team"},
    "mdm.specialist": _SPECIALIST,
    "mdm.team_lead": _LEAD,
    "gpo.specialist": _SPECIALIST,
    "gpo.team_lead": _LEAD,
    "technology.specialist": _SPECIALIST,
    "technology.team_lead": _LEAD,
    "customer_success.specialist": _SPECIALIST,
    "customer_success.team_lead": _LEAD,
    "bd.sales_ae": {"queue.view_own", "signoff.business_unit", "case.release"},
    "portal.admin": set(),  # its dev, QA and local grant (PWLOGIN_0002) is off in this database
    # 241224-04-WF_ReleaseV2.4: the external personas of Flow v2.4 (proposed, pending sign-off)
    "primary": {
        "access.send_invitation",
        "onboarding.view",
        "document.upload",
        "task.complete_own",
        "document.sign",
    },
    "secondary": {
        "access.send_invitation",
        "onboarding.view",
        "document.upload",
        "task.complete_own",
    },
    "external.licensing_compliance": {"document.upload", "task.complete_own"},
    "external.accounts_payable": {"document.upload", "task.complete_own", "document.sign"},
    "external.business_operations": {"task.complete_own", "document.sign"},
    "external.credit_signatory": {"task.complete_own", "document.sign"},
    "external.gpo_signatory": {"task.complete_own", "document.sign"},
}

_CODES_OF_ROLE = (
    "SELECT p.code FROM onboard.auth_permission p "
    "JOIN onboard.auth_group_permission gp ON gp.permission_uid = p.uid "
    "JOIN onboard.auth_group g ON g.uid = gp.group_uid WHERE g.group_name = :g"
)
_ROLES_HOLDING_ANYTHING = (
    "SELECT DISTINCT g.group_name FROM onboard.auth_group g "
    "JOIN onboard.auth_group_permission gp ON gp.group_uid = g.uid"
)


@pytest.mark.parametrize("role", sorted(ROLE_PERMISSIONS))
async def test_a_role_holds_exactly_its_permissions(conn: AsyncConnection, role: str) -> None:
    exists = await column(
        conn, "SELECT group_name FROM onboard.auth_group WHERE group_name = :g", g=role
    )
    assert exists == [role], f"the role {role} does not exist"
    assert set(await column(conn, _CODES_OF_ROLE, g=role)) == ROLE_PERMISSIONS[role]


async def test_no_role_outside_the_list_holds_a_permission(conn: AsyncConnection) -> None:
    holders = set(await column(conn, _ROLES_HOLDING_ANYTHING))
    expected = {role for role, codes in ROLE_PERMISSIONS.items() if codes}
    assert holders - expected == set(), "a role that is not in ROLE_PERMISSIONS holds permissions"


async def test_every_permission_in_the_list_exists(conn: AsyncConnection) -> None:
    known = set(await column(conn, "SELECT code FROM onboard.auth_permission"))
    used = {code for codes in ROLE_PERMISSIONS.values() for code in codes}
    assert used <= known, f"unknown permission codes: {sorted(used - known)}"
