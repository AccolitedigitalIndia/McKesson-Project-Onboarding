"""The departments of the staff task model, and the role keys that belong to them.

A department (credit, mdm, gpo, technology, customer_success) has a team lead role and a specialist
role, ``<department>.team_lead`` and ``<department>.specialist``. A task for a department goes to
the team lead first; the lead assigns it to a specialist by hand. Onboarding is not in this list:
its team lead sees every case of the tenant (the permission ``case.view_all_in_tenant``, mapped by
VIS_0001) and its specialist sees the cases they own (see the runner's ``app.visibility``).

Migration TASK_0001 keeps a frozen copy of these keys (migrations never import application code).
"""

from __future__ import annotations

DEPARTMENTS: tuple[str, ...] = ("credit", "mdm", "gpo", "technology", "customer_success")

TEAM_LEAD = "team_lead"
SPECIALIST = "specialist"

# Roles that held the full view by name before VIS_0001. The full view is now the permission
# ``case.view_all_in_tenant`` (read from the database), so this set only keeps these roles out of
# the "addressed by role alone" task list (``Viewer.other_roles``); it decides nobody's view.
# ADR-0008 still limits the view to the person's tenants; the super tenant sees all of them.
FULL_VIEW_ROLES: frozenset[str] = frozenset({"onboarding.team_lead", "portal.admin"})
ONBOARDING_SPECIALIST = "onboarding.specialist"

# Permissions of a department team lead. TASK_0001 maps them in every environment (the first
# release goes out without a separate approval of the mapping).
TEAM_LEAD_PERMISSIONS: frozenset[str] = frozenset(
    {"queue.view_own", "queue.view_team", "task.reassign", "signoff.business_unit"}
)


def team_lead_role(department: str) -> str:
    return f"{department}.{TEAM_LEAD}"


def specialist_role(department: str) -> str:
    return f"{department}.{SPECIALIST}"


def department_of(role: str | None) -> str | None:
    """The department a role key belongs to (``credit.specialist`` and ``credit.team_lead`` give
    ``credit``), or None for any other role (``bd.sales_ae``, ``onboarding.team_lead``,
    ``primary``)."""
    if not role or "." not in role:
        return None
    department, _, kind = role.partition(".")
    if department in DEPARTMENTS and kind in (TEAM_LEAD, SPECIALIST):
        return department
    return None


def is_team_lead(role: str) -> bool:
    return department_of(role) is not None and role.endswith(f".{TEAM_LEAD}")
