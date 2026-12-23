"""Database migration (Alembic), not a test: applies this data change to the real database.

The Team Lead sees every case of its tenants: hold and cancel reach them (MPL-1064)

``VIS_0001`` maps ``case.view_all_in_tenant`` to ``onboarding.team_lead`` only where the role
already holds some permission. The Team Lead held none until PERM_0002 and PERM_0003, so on a
database that had been emptied by ROLE_0001 the mapping was skipped, and a Team Lead outside the
McKesson tenant saw only the cases it owns or has a task on: hold and cancel of any other case
answered 404 (``case_visible`` in the runner's ``app/routes/case_actions.py``). This maps the code
now that the role holds permissions. Proposed, pending product confirmation; it is the Team Lead's
row of ``VISIBILITY_ROLES`` in the permission matrix, and an administrator can move it on the
Permissions page.

The permission (created by VIS_0001) and the group must exist, and the group must be active: a
missing one stops the migration with a message naming it, so it cannot pass without doing its job.
The insert is guarded (``ON CONFLICT DO NOTHING``), so running it twice changes nothing.

The downgrade removes exactly this mapping.

Revision ID: PERM_0004
Revises: PERM_0003
"""

import sqlalchemy as sa
from alembic import op

revision = "PERM_0004"
down_revision = "PERM_0003"
branch_labels = None
depends_on = None

_GROUP = "onboarding.team_lead"
_CODE = "case.view_all_in_tenant"

_INSERT = (
    "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
    "SELECT g.uid, p.uid FROM onboard.auth_group g, onboard.auth_permission p "
    "WHERE g.group_name = :n AND p.code = :c "
    "ON CONFLICT (group_uid, permission_uid) DO NOTHING"
)


def upgrade() -> None:
    bind = op.get_bind()
    op.execute(
        f"""
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM onboard.auth_permission p WHERE p.code = '{_CODE}') THEN
    RAISE EXCEPTION 'Cannot apply PERM_0004: missing permission(s): {_CODE}';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM onboard.auth_group g WHERE g.group_name = '{_GROUP}' AND g.is_active
  ) THEN
    RAISE EXCEPTION 'Cannot apply PERM_0004: missing or inactive role(s): {_GROUP}';
  END IF;
END
$$
"""
    )
    bind.execute(sa.text(_INSERT), {"n": _GROUP, "c": _CODE})


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "DELETE FROM onboard.auth_group_permission WHERE group_uid IN "
            "(SELECT uid FROM onboard.auth_group WHERE group_name = :n) "
            "AND permission_uid IN (SELECT uid FROM onboard.auth_permission WHERE code = :c)"
        ),
        {"n": _GROUP, "c": _CODE},
    )
