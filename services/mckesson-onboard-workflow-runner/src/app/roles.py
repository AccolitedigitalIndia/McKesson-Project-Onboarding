"""The roles the runner knows by name (review RUN-7, RUN-10).

``for_role`` of a task is free text in the database. A role that nobody holds hides the task from
everyone but the full-view roles, so the create_task sender logs a warning for a role outside
``KNOWN_TASK_ROLES`` (a typo in a published workflow), and the staff picker lists only
``LISTABLE_ROLES``.
"""

from __future__ import annotations

from mckesson_db.departments import DEPARTMENTS, specialist_role, team_lead_role

from app.adapters.base import ADAPTER_ROLE

# The roles a task owner picker may list: the roles a workflow names as an owner, the department
# leads and specialists, sales, and the customer-contact roles. Never ``portal.admin`` or a
# ``system.*`` role.
LISTABLE_ROLES: frozenset[str] = frozenset(
    {"onboarding.specialist", "onboarding.team_lead", "bd.sales_ae", "primary", "secondary"}
    | {specialist_role(d) for d in DEPARTMENTS}
    | {team_lead_role(d) for d in DEPARTMENTS}
)
LISTABLE_PREFIXES = ("external.",)

# A task may also be addressed to the administrator or to the label of a simulated outside system.
KNOWN_TASK_ROLES: frozenset[str] = LISTABLE_ROLES | {"portal.admin", ADAPTER_ROLE}


def listable(role: str) -> bool:
    return role in LISTABLE_ROLES or role.startswith(LISTABLE_PREFIXES)


def known_task_role(role: str) -> bool:
    return role in KNOWN_TASK_ROLES or role.startswith(LISTABLE_PREFIXES)
