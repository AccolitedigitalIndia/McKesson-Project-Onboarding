"""Database migration (Alembic), not a test: applies this data change to the real database.

The Team Lead may hold and cancel a case (MPL-1064)

PERM_0001 created ``case.hold`` and ``case.cancel`` and mapped them to no role. The case action
door (hold, resume, cancel) needs a holder: ``onboarding.team_lead`` gets both (proposed, pending
product confirmation; an administrator can move them on the Permissions page).

The two permissions (created by PERM_0001) and the group must exist, and the group must be active:
a missing one stops the migration with a message naming it, so it cannot pass without doing its
job. The insert is guarded (``ON CONFLICT DO NOTHING``), so running it twice changes nothing.

The downgrade removes exactly these two mappings.

Revision ID: PERM_0002
Revises: WFR_0006
"""

import sqlalchemy as sa
from alembic import op

revision = "PERM_0002"
down_revision = "WFR_0006"
branch_labels = None
depends_on = None

_GROUP = "onboarding.team_lead"
_CODES = ["case.hold", "case.cancel"]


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
    RAISE EXCEPTION 'Cannot apply PERM_0002: missing permission(s): %', missing;
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM onboard.auth_group g WHERE g.group_name = '{_GROUP}' AND g.is_active
  ) THEN
    RAISE EXCEPTION 'Cannot apply PERM_0002: missing or inactive role(s): {_GROUP}';
  END IF;
END
$$
"""
    )
    for code in _CODES:
        bind.execute(
            sa.text(
                "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
                "SELECT g.uid, p.uid FROM onboard.auth_group g, onboard.auth_permission p "
                "WHERE g.group_name = :n AND p.code = :c "
                "ON CONFLICT (group_uid, permission_uid) DO NOTHING"
            ),
            {"n": _GROUP, "c": code},
        )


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
