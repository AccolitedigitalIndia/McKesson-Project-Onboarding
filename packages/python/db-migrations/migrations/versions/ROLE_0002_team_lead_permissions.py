"""Database migration (Alembic), not a test: applies this data change to the real database.

Permissions for the three roles ROLE_0001 created

sales.account_manager, customer_success.specialist and technology.specialist have no team-lead role
of their own, and credit.team_lead (the only non-onboarding team-lead role that was ever defined) is
no longer a role. They get the set credit.team_lead held: queue.view_own, queue.view_team,
signoff.business_unit, task.reassign, validation.override and case.view_cross_team.

Only these three roles are changed; every other role keeps what it holds (after ROLE_0001 that is
nothing). The permissions (created by migration 0011) and the three roles (created by ROLE_0001)
must exist, and the roles must be active: a missing one stops the migration with a message naming
it, so it cannot pass without doing its job. The insert is guarded (``ON CONFLICT DO NOTHING``),
so running it twice changes nothing.

The downgrade removes exactly these mappings.

The readable source is the permission_matrix module of the models package; this file holds a
frozen copy (migrations never import application code) and a test keeps the two identical.

Revision ID: ROLE_0002
Revises: ROLE_0001
"""

import sqlalchemy as sa
from alembic import op

revision = "ROLE_0002"
down_revision = "ROLE_0001"
branch_labels = None
depends_on = None

_ROLES = ["sales.account_manager", "customer_success.specialist", "technology.specialist"]
_CODES = [
    "queue.view_own",
    "queue.view_team",
    "signoff.business_unit",
    "task.reassign",
    "validation.override",
    "case.view_cross_team",
]


def upgrade() -> None:
    bind = op.get_bind()
    # Stop, naming what is missing, instead of mapping nothing: a permission or role that an
    # administrator removed would otherwise make this migration pass without doing its job.
    roles = ", ".join(f"'{r}'" for r in _ROLES)
    codes = ", ".join(f"'{c}'" for c in _CODES)
    op.execute(
        f"""
DO $$
DECLARE missing text;
BEGIN
  SELECT string_agg(c, ', ') INTO missing FROM unnest(ARRAY[{codes}]) AS c
  WHERE NOT EXISTS (SELECT 1 FROM onboard.auth_permission p WHERE p.code = c);
  IF missing IS NOT NULL THEN
    RAISE EXCEPTION 'Cannot apply ROLE_0002: missing permission(s): %', missing;
  END IF;
  SELECT string_agg(r, ', ') INTO missing FROM unnest(ARRAY[{roles}]) AS r
  WHERE NOT EXISTS (
    SELECT 1 FROM onboard.auth_group g WHERE g.group_name = r AND g.is_active
  );
  IF missing IS NOT NULL THEN
    RAISE EXCEPTION 'Cannot apply ROLE_0002: missing or inactive role(s): %', missing;
  END IF;
END
$$
"""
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
            "(SELECT uid FROM onboard.auth_group WHERE group_name = ANY(:roles)) "
            "AND permission_uid IN "
            "(SELECT uid FROM onboard.auth_permission WHERE code = ANY(:codes))"
        ),
        {"roles": _ROLES, "codes": _CODES},
    )
