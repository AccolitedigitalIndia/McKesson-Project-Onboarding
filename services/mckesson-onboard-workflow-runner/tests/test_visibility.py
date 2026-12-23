"""The visibility rules of ``app.visibility``, without a database: which roles see everything,
what a department user is limited to, and that a caller with nothing sees nothing."""

from __future__ import annotations

import uuid

from mckesson_db.access import tenant_scope
from mckesson_db.permission_matrix import VIEW_ALL_IN_TENANT

from app.visibility import Viewer, case_condition, nobody, scope_condition, task_condition

ME = uuid.uuid4()
PS = uuid.uuid4()


def viewer(
    *roles: str, everything: bool = False, permissions: frozenset[str] = frozenset()
) -> Viewer:
    scope = (
        tenant_scope([uuid.UUID("00000000-0000-0000-0000-000000010000")])
        if everything
        else tenant_scope([PS])
    )
    return Viewer(uid=ME, roles=frozenset(roles), scope=scope, permissions=permissions)


def test_the_view_all_permission_and_the_super_tenant_see_everything() -> None:
    held = frozenset({VIEW_ALL_IN_TENANT})
    for v in (
        viewer("onboarding.team_lead", permissions=held),
        viewer("portal.admin", permissions=held),
        viewer("some.new_role", permissions=held),  # any role an administrator maps it to
        viewer(everything=True),
        Viewer(uid=None, roles=frozenset(), scope=tenant_scope([PS]), dev=True),
    ):
        assert task_condition(v) == ("TRUE", {})
        assert case_condition(v) == ("TRUE", {})


def test_a_role_name_alone_gives_no_full_view() -> None:
    """The view comes from the permission: the Team Lead role without it sees what it owns, what it
    is assigned and what its tasks reach, like anyone else."""
    for role in ("onboarding.team_lead", "portal.admin"):
        v = viewer(role, permissions=frozenset({"queue.view_own", "queue.view_team"}))
        assert not v.full
        assert task_condition(v)[0] != "TRUE" and case_condition(v)[0] != "TRUE"


def test_other_permissions_that_open_team_tabs_do_not_give_full_view() -> None:
    """Sales, Technology, Customer Success and every department lead hold these codes."""
    for code in ("case.view_cross_team", "queue.view_team"):
        assert not viewer("bd.sales_ae", permissions=frozenset({code})).full


def test_a_caller_with_no_person_or_no_role_sees_only_what_is_theirs() -> None:
    assert task_condition(nobody()) == ("FALSE", {})
    assert case_condition(nobody()) == ("FALSE", {})
    sql, params = task_condition(viewer())
    assert "c.owner_user_uid = :me" in sql and "t.for_user_uid = :me" in sql
    assert set(params) == {"me"}, "no role adds nothing to the owner and assignee rules"


def test_a_department_specialist_sees_only_assigned_tasks_but_opens_the_departments_cases() -> None:
    v = viewer("credit.specialist")
    sql, params = task_condition(v)
    assert "lead_depts" not in params and "other_roles" not in params
    assert "for_role" not in sql, "an unassigned department task is not theirs"
    case_sql, case_params = case_condition(v)
    assert case_params["depts"] == ["credit"] and "t.for_role" in case_sql


def test_a_department_team_lead_sees_every_task_of_the_department() -> None:
    sql, params = task_condition(viewer("mdm.team_lead"))
    assert params["lead_depts"] == ["mdm"] and "lead_depts" in sql


def test_an_onboarding_specialist_is_not_given_every_task_addressed_to_the_role() -> None:
    v = viewer("onboarding.specialist")
    _, params = task_condition(v)
    assert "other_roles" not in params, "they see their own cases only, not the whole role queue"


def test_other_roles_see_only_unassigned_tasks_addressed_to_the_role() -> None:
    sql, params = task_condition(viewer("bd.sales_ae"))
    assert params["other_roles"] == ["bd.sales_ae"]
    assert "t.for_user_uid IS NULL" in sql


def test_the_tenant_scope_is_applied_first_and_an_empty_scope_matches_nothing() -> None:
    sql, params = scope_condition(viewer("credit.team_lead"))
    assert "owning_tenant_uid" in sql and params["own"] == [PS]
    empty = Viewer(uid=ME, roles=frozenset({"onboarding.team_lead"}), scope=tenant_scope([]))
    sql, params = scope_condition(empty)
    assert params["own"] == [], "an empty scope is an empty list, never 'no filter'"
