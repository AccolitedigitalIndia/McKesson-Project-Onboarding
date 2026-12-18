# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema and data change to the real database.

Staff task assignment, phase 1: a task can be assigned to one person, and every department has a
team lead role.

* The person a task is given to is ``runtime.task.for_user_uid`` (WFE_0010); null means the task
  stays in the lead's queue. This migration adds ``task_type`` (text, set when the task is made; the
  SLA is set per type) and an index for the open tasks of a role.
* New internal roles ``credit.team_lead``, ``mdm.team_lead``, ``gpo.team_lead``,
  ``technology.team_lead`` and ``customer_success.team_lead``. (The specialist roles exist already:
  ROLE_0001 added ``customer_success.specialist`` and ``technology.specialist``.)
* The new roles are given four permissions in **every environment** (``queue.view_own``,
  ``queue.view_team``, ``task.reassign``, ``signoff.business_unit``): the first release goes out without
  a separate approval of the mapping (decided for this release).
* The five department specialist roles are given the two permissions a specialist needs to work
  the tasks assigned to them: ``queue.view_own`` and ``signoff.business_unit`` (to approve). Without
  them a role holds nothing and gets no session, so a lead could assign a task to a person who
  cannot sign in.

The upgrade only adds: a team lead role an administrator deactivated stays deactivated, and a
mapping already there is left as it is. The downgrade drops ``task_type`` and the index, removes the
team leads' mapping and the specialists' two mappings, and removes the team lead roles only if
nobody holds them. ``auth_group_permission`` has no author or date column, so the downgrade cannot
tell a mapping this migration made from one an administrator made before it: it removes both, which
puts the database back as ROLE_0003 left it (the next migration down expects that).

Revision ID: TASK_0001
Revises: WFR_0004
"""

import sqlalchemy as sa
from alembic import op

revision = "TASK_0001"
down_revision = "WFR_0004"
branch_labels = None
depends_on = None

# Frozen copies of the department names of the models package (a unit test compares them).
_DEPARTMENTS = ("credit", "mdm", "gpo", "technology", "customer_success")
_DESCRIPTIONS = {
    "credit": "Credit Team Lead",
    "mdm": "MDM Team Lead",
    "gpo": "GPO Team Lead",
    "technology": "Technology Team Lead",
    "customer_success": "Customer Success Team Lead",
}
_ROLES = [f"{d}.team_lead" for d in _DEPARTMENTS]
_CODES = ["queue.view_own", "queue.view_team", "task.reassign", "signoff.business_unit"]
_SPECIALISTS = [f"{d}.specialist" for d in _DEPARTMENTS]
_SPECIALIST_CODES = ["queue.view_own", "signoff.business_unit"]
_MAPPING = [(r, c) for r in _ROLES for c in _CODES] + [
    (r, c) for r in _SPECIALISTS for c in _SPECIALIST_CODES
]

_UPGRADE_SCHEMA = [
    "ALTER TABLE runtime.task ADD COLUMN IF NOT EXISTS task_type text",
    "CREATE INDEX IF NOT EXISTS task_for_role_open_idx ON runtime.task (for_role) "
    "WHERE status IN ('open', 'in_progress')",
]

_DOWNGRADE_SCHEMA = [
    "DROP INDEX IF EXISTS runtime.task_for_role_open_idx",
    "ALTER TABLE runtime.task DROP COLUMN IF EXISTS task_type",
]


def upgrade() -> None:
    bind = op.get_bind()
    for statement in _UPGRADE_SCHEMA:
        op.execute(statement)
    for department in _DEPARTMENTS:
        bind.execute(
            sa.text(
                "INSERT INTO onboard.auth_group (group_name, description, role_type) "
                "VALUES (:n, :d, 'internal') ON CONFLICT (group_name) DO NOTHING"
            ),
            {"n": f"{department}.team_lead", "d": _DESCRIPTIONS[department]},
        )
    for role, code in _MAPPING:
        bind.execute(
            sa.text(
                "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
                "SELECT g.uid, p.uid FROM onboard.auth_group g, onboard.auth_permission p "
                "WHERE g.group_name = :n AND p.code = :c "
                "ON CONFLICT (group_uid, permission_uid) DO NOTHING"
            ),
            {"n": role, "c": code},
        )


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "DELETE FROM onboard.auth_group_permission WHERE group_uid IN "
            "(SELECT uid FROM onboard.auth_group WHERE group_name = ANY(:roles))"
        ),
        {"roles": _ROLES},
    )
    bind.execute(
        sa.text(
            "DELETE FROM onboard.auth_group_permission WHERE group_uid IN "
            "(SELECT uid FROM onboard.auth_group WHERE group_name = ANY(:roles)) "
            "AND permission_uid IN (SELECT uid FROM onboard.auth_permission WHERE code = ANY(:codes))"
        ),
        {"roles": _SPECIALISTS, "codes": _SPECIALIST_CODES},
    )
    # a role someone holds is left in place: removing it would drop their access without a word
    bind.execute(
        sa.text(
            "DELETE FROM onboard.auth_group g WHERE g.group_name = ANY(:roles) "
            "AND NOT EXISTS (SELECT 1 FROM onboard.user_group ug WHERE ug.group_uid = g.uid)"
        ),
        {"roles": _ROLES},
    )
    for statement in _DOWNGRADE_SCHEMA:
        op.execute(statement)
