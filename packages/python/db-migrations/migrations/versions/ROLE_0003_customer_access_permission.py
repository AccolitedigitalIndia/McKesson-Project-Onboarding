"""Database migration (Alembic), not a test: applies this data change to the real database.

Only the customer roles hold a permission: access.send_invitation (was wizard.access)

ROLE_0001 removed every role-permission mapping and ROLE_0002 mapped only three staff roles, so
``primary`` and ``secondary`` (the customer contacts) held nothing: every customer call that needs
the customer permission (for example ``GET /customer/{id}`` after sign-up) was a 403. This:

* renames the permission migration 0011 seeded as ``wizard.access`` to ``access.send_invitation``
  (the same row, so it keeps its id and its description; nothing else changes about it), and
* maps it to ``primary`` and ``secondary`` again, as the permission matrix says, and
* takes back what ROLE_0002 gave the three staff roles (sales.account_manager,
  customer_success.specialist, technology.specialist: the former credit.team_lead set), so the
  customer roles are the only ones holding a permission until the staff mappings are signed off.
  Only those exact mappings are deleted (a mapping someone added since is not touched).

The permission and the customer roles must exist, and the roles must be active: a missing one stops
the migration with a message naming it, so it cannot pass without doing its job. The rename and the
insert are guarded (an existing new name is left alone, ``ON CONFLICT DO NOTHING``), so running it
twice changes nothing.

The downgrade removes the customer mappings, renames the permission back to ``wizard.access`` and
gives the three staff roles their ROLE_0002 set back.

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
_OLD_CODE = "wizard.access"
_NEW_CODE = "access.send_invitation"
_CODES = [_NEW_CODE]

# What ROLE_0002 mapped (frozen copy of its values): taken back here, restored by the downgrade.
_STAFF_ROLES = ["sales.account_manager", "customer_success.specialist", "technology.specialist"]
_STAFF_CODES = [
    "queue.view_own",
    "queue.view_team",
    "signoff.business_unit",
    "task.reassign",
    "validation.override",
    "case.view_cross_team",
]

_RENAME = (
    "UPDATE onboard.auth_permission SET code = :new WHERE code = :old "
    "AND NOT EXISTS (SELECT 1 FROM onboard.auth_permission WHERE code = :new)"
)
_DELETE = (
    "DELETE FROM onboard.auth_group_permission WHERE group_uid IN "
    "(SELECT uid FROM onboard.auth_group WHERE group_name = ANY(:roles)) "
    "AND permission_uid IN "
    "(SELECT uid FROM onboard.auth_permission WHERE code = ANY(:codes))"
)
_INSERT = (
    "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
    "SELECT g.uid, p.uid FROM onboard.auth_group g, onboard.auth_permission p "
    "WHERE g.group_name = :n AND p.code = :c "
    "ON CONFLICT (group_uid, permission_uid) DO NOTHING"
)


def upgrade() -> None:
    bind = op.get_bind()
    bind.execute(sa.text(_RENAME), {"old": _OLD_CODE, "new": _NEW_CODE})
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
            bind.execute(sa.text(_INSERT), {"n": role, "c": code})
    bind.execute(sa.text(_DELETE), {"roles": _STAFF_ROLES, "codes": _STAFF_CODES})


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(sa.text(_DELETE), {"roles": _ROLES, "codes": _CODES})
    bind.execute(sa.text(_RENAME), {"old": _NEW_CODE, "new": _OLD_CODE})
    # ROLE_0002's set, back to the three staff roles (a role or permission an administrator has
    # removed since is skipped: the insert selects nothing for it).
    for role in _STAFF_ROLES:
        for code in _STAFF_CODES:
            bind.execute(sa.text(_INSERT), {"n": role, "c": code})
