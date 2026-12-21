"""Database migration (Alembic), not a test: applies this data change to the real database.

The Team Lead may see the task queues and answer and replay its alerts (MPL-1064)

A dead letter raises a task for ``onboarding.team_lead``. To list it the role needs a view code,
to answer it an act code and to replay the failed action a retry code (the runner's
``app/permissions.py``). PERM_0002 gave it only ``case.hold`` and ``case.cancel``. This gives it
the smallest set that covers all three: ``queue.view_own`` and ``queue.view_team`` (view) and
``task.reassign`` (act and retry). Proposed, pending product confirmation; all three are already
the Team Lead's in the permission matrix (migration 0011's set, emptied by ROLE_0001), and an
administrator can move them on the Permissions page.

The three permissions (created by 0011) and the group must exist, and the group must be active: a
missing one stops the migration with a message naming it, so it cannot pass without doing its job.
The insert is guarded (``ON CONFLICT DO NOTHING``), so running it twice changes nothing.

The downgrade removes exactly these three mappings.

Revision ID: PERM_0003
Revises: PERM_0002
"""

import sqlalchemy as sa
from alembic import op

revision = "PERM_0003"
down_revision = "PERM_0002"
branch_labels = None
depends_on = None

_GROUP = "onboarding.team_lead"
_CODES = ["queue.view_own", "queue.view_team", "task.reassign"]

_INSERT = (
    "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
    "SELECT g.uid, p.uid FROM onboard.auth_group g, onboard.auth_permission p "
    "WHERE g.group_name = :n AND p.code = :c "
    "ON CONFLICT (group_uid, permission_uid) DO NOTHING"
)


def upgrade() -> None:
    bind = op.get_bind()
    codes = ", ".join(f"'{c}'" for c in _CODES)
    op.execute(
        f"""
DO $$
DECLARE missing text;
BEGIN
  SELECT string_agg(c, ', ') INTO missing FROM unnest(ARRAY[{codes}]) AS c
  WHERE NOT EXISTS (SELECT 1 FROM onboard.auth_permission p WHERE p.code = c);
  IF missing IS NOT NULL THEN
    RAISE EXCEPTION 'Cannot apply PERM_0003: missing permission(s): %', missing;
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM onboard.auth_group g WHERE g.group_name = '{_GROUP}' AND g.is_active
  ) THEN
    RAISE EXCEPTION 'Cannot apply PERM_0003: missing or inactive role(s): {_GROUP}';
  END IF;
END
$$
"""
    )
    for code in _CODES:
        bind.execute(sa.text(_INSERT), {"n": _GROUP, "c": code})


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "DELETE FROM onboard.auth_group_permission WHERE group_uid IN "
            "(SELECT uid FROM onboard.auth_group WHERE group_name = :n) "
            "AND permission_uid IN "
            "(SELECT uid FROM onboard.auth_permission WHERE code = ANY(:codes))"
        ),
        {"n": _GROUP, "codes": _CODES},
    )
