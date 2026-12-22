"""Who may see which case and which task (the staff task model, narrowing ADR-0008's tenant scope).

The tenant scope stays the first rule: a case outside the caller's tenants is never visible. Inside
it, the caller's roles decide:

* A person who holds the permission ``case.view_all_in_tenant`` (migration VIS_0001 maps it to
  ``onboarding.team_lead`` and ``portal.admin``; an administrator can map it to another role), and a
  member of the super tenant: every case and task of the tenants they may see. The permission is
  read from the database on each call (``Actor.permissions``), never from a role name written here.
* The owner of a case (``owner_user_uid``), whatever role they hold: every task of that case. This
  is how an Onboarding Specialist sees the cases they own, and only those.
* A department team lead (``credit.team_lead`` ...): every task of the department, assigned or not,
  and the cases that have, or once had, a task for the department.
* A department specialist (``credit.specialist`` ...): only the tasks assigned to them, and the
  cases that have, or once had, a task for the department.
* Any other role (for example ``bd.sales_ae``): the unassigned tasks addressed to the role, as
  before, and the cases that have such a task.
* A task assigned to a person is seen only by that person, the department's team lead, the case
  owner and the full-view roles.

A caller with no roles, no tenants or no owned case sees nothing. The local Runner has no sign-in
(``Actor.dev``) and sees everything its tenant scope allows. The rules live here only. The task
routes (list, read, approve, assign), the outbox retry, ``GET /cases/{id}/view`` and the
handoff-readiness route ask this module (a case or task the caller may not see is a 404, the same
as one that does not exist). The document upload applies ``case_visible`` after its tenant scope
(a department specialist with no task on the case gets the same 404). The events routes still check
only the tenant scope and the permission of the route: a role-level rule on them is not built yet.

A person's roles are added together over every internal tenant they belong to (ADR-0008), so a
lead of a department in one tenant is a lead of it in every tenant of their scope. That is
intended; ``user_group.tenant_uid`` does not narrow it.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any

from mckesson_db.access import TenantScope, tenant_scope
from mckesson_db.departments import (
    FULL_VIEW_ROLES,
    ONBOARDING_SPECIALIST,
    department_of,
    is_team_lead,
)
from mckesson_db.permission_matrix import VIEW_ALL_IN_TENANT
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.deps import Actor
from app.repository.staff import StaffRepository

DEPT = "split_part(t.for_role, '.', 1)"


@dataclass(frozen=True)
class Viewer:
    """The person a call is made for: their user id, active roles and tenant scope."""

    uid: uuid.UUID | None
    roles: frozenset[str]
    scope: TenantScope
    dev: bool = False  # the local Runner: no sign-in, no roles
    # the permission codes the person holds now (read from the database on this call)
    permissions: frozenset[str] = frozenset()

    @property
    def full(self) -> bool:
        """Sees every case and task of their tenant scope: the super tenant, the local Runner, or a
        person holding ``case.view_all_in_tenant``. The tenant scope itself is never widened by a
        permission (``scope_condition`` always applies)."""
        return self.dev or self.scope.everything or VIEW_ALL_IN_TENANT in self.permissions

    @property
    def lead_departments(self) -> list[str]:
        return sorted({d for r in self.roles if (d := department_of(r)) and is_team_lead(r)})

    @property
    def departments(self) -> list[str]:
        """Departments the person works in, as lead or specialist."""
        return sorted({d for r in self.roles if (d := department_of(r))})

    @property
    def other_roles(self) -> list[str]:
        """Roles that address tasks by role alone (not a department, not an onboarding role)."""
        return sorted(
            r
            for r in self.roles
            if department_of(r) is None
            and r not in FULL_VIEW_ROLES
            and r != ONBOARDING_SPECIALIST
            and not r.startswith("onboarding.")
        )


def nobody() -> Viewer:
    return Viewer(uid=None, roles=frozenset(), scope=tenant_scope([]))


async def build_viewer(session: AsyncSession, person: Actor | None, scope: TenantScope) -> Viewer:
    """The viewer for a call. No actor (a caller that is not a person) sees nothing."""
    if person is None:
        return nobody()
    if person.uid is None:  # the local Runner
        return Viewer(uid=None, roles=frozenset(), scope=scope, dev=True)
    roles = await StaffRepository().roles_of(person.uid)
    return Viewer(uid=person.uid, roles=roles, scope=scope, permissions=person.permissions)


def task_condition(viewer: Viewer) -> tuple[str, dict[str, Any]]:
    """SQL for ``t`` (runtime.task) joined with ``c`` (runtime.onboarding_case): the tasks the
    viewer may see inside their tenant scope. The tenant scope itself is applied by the caller."""
    if viewer.full:
        return "TRUE", {}
    if viewer.uid is None:
        return "FALSE", {}
    parts = ["c.owner_user_uid = :me", "t.for_user_uid = :me"]
    params: dict[str, Any] = {"me": viewer.uid}
    if viewer.lead_departments:
        parts.append(f"{DEPT} = ANY(CAST(:lead_depts AS text[]))")
        params["lead_depts"] = viewer.lead_departments
    if viewer.other_roles:
        parts.append("(t.for_role = ANY(CAST(:other_roles AS text[])) AND t.for_user_uid IS NULL)")
        params["other_roles"] = viewer.other_roles
    return "(" + " OR ".join(parts) + ")", params


def case_condition(viewer: Viewer) -> tuple[str, dict[str, Any]]:
    """SQL for ``c`` (runtime.onboarding_case): the cases the viewer may open."""
    if viewer.full:
        return "TRUE", {}
    if viewer.uid is None:
        return "FALSE", {}
    parts = [
        "c.owner_user_uid = :me",
        "EXISTS (SELECT 1 FROM runtime.task t "
        "WHERE t.onboarding_case_uid = c.uid AND t.for_user_uid = :me)",
    ]
    params: dict[str, Any] = {"me": viewer.uid}
    if viewer.departments:
        parts.append(
            f"EXISTS (SELECT 1 FROM runtime.task t WHERE t.onboarding_case_uid = c.uid "
            f"AND {DEPT} = ANY(CAST(:depts AS text[])))"
        )
        params["depts"] = viewer.departments
    if viewer.other_roles:
        parts.append(
            "EXISTS (SELECT 1 FROM runtime.task t WHERE t.onboarding_case_uid = c.uid "
            "AND t.for_role = ANY(CAST(:other_roles AS text[])))"
        )
        params["other_roles"] = viewer.other_roles
    return "(" + " OR ".join(parts) + ")", params


def scope_condition(viewer: Viewer) -> tuple[str, dict[str, Any]]:
    """The tenant scope of ADR-0008 on ``c``. An empty scope matches nothing."""
    if viewer.scope.everything:
        return "TRUE", {}
    return "c.owning_tenant_uid = ANY(CAST(:own AS uuid[]))", {
        "own": sorted(viewer.scope.tenant_uids)
    }


@dataclass(frozen=True)
class VisibleCase:
    """A case the viewer may open, and why (``reasons``): ``full_view`` (a full-view role or the
    super tenant), ``owner`` (the viewer owns it), ``open_task`` (a task they may see is open on
    it) or ``task_history`` (none of those: it has, or once had, a task for their department or
    role)."""

    case_uid: uuid.UUID
    reasons: tuple[str, ...]


async def visible_cases(
    session: AsyncSession,
    viewer: Viewer,
    limit: int = 500,
    offset: int = 0,
    case_uid: uuid.UUID | None = None,
) -> list[VisibleCase]:
    """The cases the viewer may open, newest first (a page: ``limit`` from ``offset``; the order
    is stable; ``case_uid`` asks about that one case): the tenant scope first, then
    ``case_condition``. A case in the trash is not listed. ``open_task`` is decided by
    ``task_condition``, the same rule the task list applies, so the two cannot disagree."""
    scope_sql, scope_params = scope_condition(viewer)
    case_sql, case_params = case_condition(viewer)
    task_sql, task_params = task_condition(viewer)
    rows = await session.execute(
        text(
            "SELECT c.uid, "
            "(c.owner_user_uid IS NOT NULL AND c.owner_user_uid = CAST(:viewer AS uuid)) AS owned, "
            "EXISTS (SELECT 1 FROM runtime.task t WHERE t.onboarding_case_uid = c.uid "
            f"AND t.status IN ('open', 'in_progress') AND {task_sql}) AS has_open_task "
            "FROM runtime.onboarding_case c "
            f"WHERE c.trashed_at IS NULL AND {scope_sql} AND {case_sql} "
            "AND (CAST(:only AS uuid) IS NULL OR c.uid = CAST(:only AS uuid)) "
            "ORDER BY c.started_at DESC, c.uid LIMIT :n OFFSET :off"
        ),
        {
            "viewer": viewer.uid,
            "n": limit,
            "off": offset,
            "only": case_uid,
            **scope_params,
            **case_params,
            **task_params,
        },
    )
    listed: list[VisibleCase] = []
    for uid, owned, has_open_task in rows:
        reasons = tuple(
            reason
            for reason, applies in (
                ("full_view", viewer.full),
                ("owner", bool(owned)),
                ("open_task", bool(has_open_task)),
            )
            if applies
        )
        listed.append(VisibleCase(case_uid=uid, reasons=reasons or ("task_history",)))
    return listed


async def case_visible(session: AsyncSession, case_uid: uuid.UUID, viewer: Viewer) -> bool:
    """Whether the viewer may open the case (tenant scope and role rules together)."""
    scope_sql, scope_params = scope_condition(viewer)
    case_sql, case_params = case_condition(viewer)
    row = await session.execute(
        text(
            "SELECT 1 FROM runtime.onboarding_case c WHERE c.uid = :c "
            f"AND {scope_sql} AND {case_sql}"
        ),
        {"c": case_uid, **scope_params, **case_params},
    )
    return row.first() is not None
