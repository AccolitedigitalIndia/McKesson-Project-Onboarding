# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema and data change to the real database.

Staff task assignment, phase 1: a task can be assigned to one person, and every department has a
team lead role.

* ``runtime.task`` already has ``assigned_to`` and ``assigned_at`` (WFE_0001): the person the
  department's team lead assigned the task to (null = not assigned, it stays in the lead's queue).
  This migration adds ``task_type`` (text, set by ``create_task`` in a later release; the SLA is set
  per type) and an index for the open tasks of a role.
* New internal roles ``credit.team_lead``, ``mdm.team_lead``, ``gpo.team_lead``,
  ``technology.team_lead`` and ``customer_success.team_lead``. (The specialist roles exist already:
  ROLE_0001 added ``customer_success.specialist`` and ``technology.specialist``.)
* The new roles are given four permissions in **every environment** (``queue.view_own``,
  ``queue.view_team``, ``task.reassign``, ``signoff.business_unit``): the first release goes out without
  a separate approval of the mapping (decided for this release).

The downgrade drops ``task_type`` and the index, removes the mapping, and removes the roles only if
nobody holds them.

Revision ID: TASK_0001
Revises: WFR_0003
"""

import sqlalchemy as sa
from alembic import op

revision = "TASK_0001"
down_revision = "WFR_0003"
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
                "VALUES (:n, :d, 'internal') ON CONFLICT (group_name) DO UPDATE SET is_active = true"
            ),
            {"n": f"{department}.team_lead", "d": _DESCRIPTIONS[department]},
        )
    for role in _ROLES:
        for code in _CODES:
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
