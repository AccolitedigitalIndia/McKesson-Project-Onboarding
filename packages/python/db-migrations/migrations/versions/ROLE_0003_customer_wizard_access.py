"""Database migration (Alembic), not a test: applies this data change to the real database.

Customer roles get wizard.access back

ROLE_0001 removed every role-permission mapping and ROLE_0002 mapped only three staff roles, so
``primary`` and ``secondary`` (the customer contacts) held nothing: every customer call that needs
``wizard.access`` (for example ``GET /customers/{id}`` after sign-up) was a 403. This maps
``wizard.access`` to both roles again, as the permission matrix says.

Only these two roles are changed; every other role keeps what it holds (the staff mappings are
still pending sign-off). The permission (created by migration 0011) and the roles must exist, and
the roles must be active: a missing one stops the migration with a message naming it, so it cannot
pass without doing its job. The insert is guarded (``ON CONFLICT DO NOTHING``), so running it twice
changes nothing.

The downgrade removes exactly these mappings.

The readable source is the permission_matrix module of the models package; this file holds a
frozen copy (migrations never import application code) and a test keeps the two identical.

Revision ID: ROLE_0003
Revises: ROLE_0002
"""

import sqlalchemy as sa
from alembic import op

revision = "ROLE_0003"
down_revision = "ROLE_0002"
branch_labels = None
depends_on = None

_ROLES = ["primary", "secondary"]
# TODO: ``wizard.access`` is a catch-all. Once the customer permissions are defined, replace it with
# clearly named ones (in a new migration, and in the permission_matrix module that mirrors this).
_CODES = ["wizard.access"]


def upgrade() -> None:
    bind = op.get_bind()
    # Stop, naming what is missing, instead of mapping nothing.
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
    RAISE EXCEPTION 'Cannot apply ROLE_0003: missing permission(s): %', missing;
  END IF;
  SELECT string_agg(r, ', ') INTO missing FROM unnest(ARRAY[{roles}]) AS r
  WHERE NOT EXISTS (
    SELECT 1 FROM onboard.auth_group g WHERE g.group_name = r AND g.is_active
  );
  IF missing IS NOT NULL THEN
    RAISE EXCEPTION 'Cannot apply ROLE_0003: missing or inactive role(s): %', missing;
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
