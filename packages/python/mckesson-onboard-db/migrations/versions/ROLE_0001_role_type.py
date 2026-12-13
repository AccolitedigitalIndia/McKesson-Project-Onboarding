# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema and data change to the real database.

Role type: which roles are for staff and which for customer contacts, and the final role list

* New column ``onboard.auth_group.role_type`` (``internal`` or ``external``, NOT NULL, no default:
  a role must say who may hold it), with ``auth_group_role_type_ck``.
* The final role list is set: the nine internal roles (onboarding.specialist, onboarding.team_lead,
  credit.specialist, mdm.specialist, gpo.specialist, sales.account_manager,
  customer_success.specialist, technology.specialist, portal.admin) and the two external ones
  (primary, secondary). The three roles that are new (sales.account_manager,
  customer_success.specialist, technology.specialist) are created.
* Every role loses every permission: all rows of ``auth_group_permission`` are deleted. The
  permissions themselves (``auth_permission``) are kept. Until permissions are mapped again a role
  holds nothing, and a role that holds nothing is denied everything (deny by default). That includes
  ``portal.admin``: it no longer holds ``roles.manage``, so nobody can open the admin screen until
  that is mapped again.
* Three roles are removed: credit.team_lead, onboarding.reviewer and onboarding.viewer are deleted
  when nobody holds them. Any other role that is not in the list (one an administrator created, or
  one of those three that somebody still holds) is kept but deactivated (``is_active`` false), so
  nothing an administrator made is deleted and no holder loses a role row. It is typed ``internal``,
  because only staff hold roles through ``user_group``.
* A role is given to staff only if it is internal: ``user_group`` gets a ``role_type`` column pinned
  to ``internal`` and a composite foreign key ``(group_uid, role_type)`` to ``auth_group``, like
  ``(user_uid, user_type)`` already pins the user. An external role (primary, secondary) cannot be
  given to staff, and a role that someone holds cannot change type. The migration stops if a staff
  member already holds an external role.
* A listed role keeps its ``is_active`` value: a role an administrator deactivated stays
  deactivated.

The downgrade drops the column and deletes the three new roles when nobody holds them (a held one
stays). It cannot restore what the upgrade changed: the deleted permission mappings, the deleted
roles, and the roles it deactivated stay as they are (migration 0011 holds the earlier matrix: run
``alembic downgrade 0011`` then ``upgrade`` again only on a database you can rebuild). Known edge
case: if an administrator had already created a role with one of the three new names, the upgrade
adopts it (sets its type) and the downgrade cannot tell it from one this migration created, so it
deletes it when nobody holds it.

The revision id has the ROLE prefix so it never collides with a revision of another branch. If
another branch is merged first, point ``down_revision`` at that branch's head (a one-line change).

Revision ID: ROLE_0001
Revises: MPL971_0001
"""

import sqlalchemy as sa
from alembic import op

revision = "ROLE_0001"
down_revision = "MPL971_0001"
branch_labels = None
depends_on = None

# role -> (role_type, description). Frozen copy: migrations never import application code.
_ROLES = {
    "onboarding.specialist": ("internal", "Onboarding Specialist"),
    "onboarding.team_lead": ("internal", "Onboarding Team Lead"),
    "credit.specialist": ("internal", "Credit / Underwriting Specialist"),
    "mdm.specialist": ("internal", "MDM Specialist"),
    "gpo.specialist": ("internal", "GPO Specialist"),
    "sales.account_manager": ("internal", "Sales Account Manager"),
    "customer_success.specialist": ("internal", "Customer Success Specialist"),
    "technology.specialist": ("internal", "Technology Specialist"),
    "portal.admin": ("internal", "Portal administrator"),
    "primary": ("external", "Customer contact (primary)"),
    "secondary": ("external", "Customer contact (secondary)"),
}

# Roles that did not exist before this migration: the only ones the downgrade may remove.
_NEW_ROLES = ["sales.account_manager", "customer_success.specialist", "technology.specialist"]

# The only roles the upgrade may delete (when nobody holds them). Any other role outside the list
# is deactivated, never deleted.
_REMOVED_ROLES = ["credit.team_lead", "onboarding.reviewer", "onboarding.viewer"]


def upgrade() -> None:
    bind = op.get_bind()
    op.execute("ALTER TABLE onboard.auth_group ADD COLUMN role_type text")
    op.execute(
        "ALTER TABLE onboard.auth_group ADD CONSTRAINT auth_group_role_type_ck "
        "CHECK (role_type IN ('internal', 'external'))"
    )
    for name, (role_type, description) in _ROLES.items():
        bind.execute(
            sa.text(
                "INSERT INTO onboard.auth_group (group_name, description, role_type) "
                "VALUES (:n, :d, :t) ON CONFLICT (group_name) DO UPDATE "
                "SET role_type = EXCLUDED.role_type"
            ),
            {"n": name, "d": description, "t": role_type},
        )
    bind.execute(sa.text("DELETE FROM onboard.auth_group_permission"))
    keep = sorted(_ROLES)
    bind.execute(
        sa.text(
            "DELETE FROM onboard.auth_group WHERE group_name = ANY(:removed) AND NOT EXISTS "
            "(SELECT 1 FROM onboard.user_group ug WHERE ug.group_uid = auth_group.uid)"
        ),
        {"removed": _REMOVED_ROLES},
    )
    bind.execute(
        sa.text("UPDATE onboard.auth_group SET is_active = false WHERE group_name <> ALL(:keep)"),
        {"keep": keep},
    )
    # What is left without a type (a held role that is not in the list, or one an administrator
    # created) is a staff role: customer contacts hold only primary and secondary.
    op.execute("UPDATE onboard.auth_group SET role_type = 'internal' WHERE role_type IS NULL")
    op.execute("ALTER TABLE onboard.auth_group ALTER COLUMN role_type SET NOT NULL")
    # A role is given to staff through user_group, so the database pins that to internal roles: the
    # composite foreign key (group_uid, role_type) only accepts a role whose type is internal, the
    # same way (user_uid, user_type) already pins the user. It also means a held role's type cannot
    # be changed. A staff member who holds an external role today stops the migration (nothing is
    # half-applied), because there is no right way to guess what to do with that assignment.
    op.execute(
        """
DO $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM onboard.user_group ug JOIN onboard.auth_group g ON g.uid = ug.group_uid
    WHERE g.role_type <> 'internal'
  ) THEN
    RAISE EXCEPTION
      'Cannot apply ROLE_0001: a staff member holds an external role (primary or secondary). Remove that assignment first.';
  END IF;
END
$$
"""
    )
    op.execute(
        # Only the target of user_group_role_fk below (a foreign key needs a unique key to point at).
        "ALTER TABLE onboard.auth_group ADD CONSTRAINT auth_group_uid_role_type_uk "
        "UNIQUE (uid, role_type)"
    )
    op.execute(
        "ALTER TABLE onboard.user_group ADD COLUMN role_type text NOT NULL DEFAULT 'internal'"
    )
    op.execute(
        "ALTER TABLE onboard.user_group ADD CONSTRAINT user_group_role_type_ck "
        "CHECK (role_type = 'internal')"
    )
    op.execute(
        "ALTER TABLE onboard.user_group ADD CONSTRAINT user_group_role_fk "
        "FOREIGN KEY (group_uid, role_type) REFERENCES onboard.auth_group (uid, role_type)"
    )


def downgrade() -> None:
    bind = op.get_bind()
    op.execute("ALTER TABLE onboard.user_group DROP CONSTRAINT IF EXISTS user_group_role_fk")
    op.execute("ALTER TABLE onboard.user_group DROP CONSTRAINT IF EXISTS user_group_role_type_ck")
    op.execute("ALTER TABLE onboard.user_group DROP COLUMN IF EXISTS role_type")
    op.execute(
        "ALTER TABLE onboard.auth_group DROP CONSTRAINT IF EXISTS auth_group_uid_role_type_uk"
    )
    for name in _NEW_ROLES:
        bind.execute(
            sa.text(
                "DELETE FROM onboard.auth_group WHERE group_name = :n AND NOT EXISTS "
                "(SELECT 1 FROM onboard.user_group ug WHERE ug.group_uid = auth_group.uid)"
            ),
            {"n": name},
        )
    op.execute("ALTER TABLE onboard.auth_group DROP CONSTRAINT IF EXISTS auth_group_role_type_ck")
    op.execute("ALTER TABLE onboard.auth_group DROP COLUMN IF EXISTS role_type")
