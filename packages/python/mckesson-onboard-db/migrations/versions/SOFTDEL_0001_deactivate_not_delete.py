# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema change to the real database.

Roles and permissions are deactivated, not deleted

Until now, taking a role, a permission, a permission-to-role mapping or a role assignment out of use
meant deleting its row, so nothing was left to say that a person once held a role or that a role once
carried a permission. From this revision such a row is kept and marked as no longer used.

* ``onboard.auth_group``, ``auth_permission``, ``auth_group_permission`` and ``user_group`` each
  carry ``is_active`` (true while the row is used) and ``deactivated_at`` (when it was taken out of
  use, null while it is used). ``auth_group`` and ``auth_permission`` already had ``is_active``;
  ``auth_group_permission`` and ``user_group`` get it here, true for every existing row.
* ``deactivated_at`` is filled from ``is_active`` by a trigger (``onboard.set_deactivated_at``), so
  every writer, the API and plain SQL alike, gets the same answer: set to now when a row becomes
  inactive (kept at the first time while it stays inactive), cleared when it becomes active again.
* Roles and permissions that were already inactive get ``deactivated_at = now()`` (the migration
  time: the database does not know when they were switched off).
* A check constraint (``<table>_deactivated_ck``) states the rule the trigger keeps:
  ``is_active = (deactivated_at IS NULL)``.

The unique keys stay as they are: a mapping or an assignment that was taken out of use is turned
back on, not inserted a second time (the API does this).

The downgrade removes the new columns, the triggers, the function and the constraints. The old schema
has no way to hold a retired mapping or assignment, so the downgrade deletes the rows that are not
active in ``auth_group_permission`` and ``user_group`` first. A role or permission that is inactive
stays, as before (``is_active`` existed already).

The revision id has the SOFTDEL prefix so it never collides with a revision of another branch. If
another branch is merged first, point ``down_revision`` at that branch's head (a one-line change).

Revision ID: SOFTDEL_0001
Revises: PWLOGIN_0003
"""

from alembic import op

revision = "SOFTDEL_0001"
down_revision = "PWLOGIN_0003"
branch_labels = None
depends_on = None

_ALL = ("auth_group", "auth_permission", "auth_group_permission", "user_group")
_NEW_IS_ACTIVE = ("auth_group_permission", "user_group")


def upgrade() -> None:
    # Every statement can run again: the workflow-release retry job stamps the database back to
    # before WFR_0001 and upgrades, which replays every later migration on the existing schema.
    for table in _NEW_IS_ACTIVE:
        op.execute(
            f"ALTER TABLE onboard.{table} ADD COLUMN IF NOT EXISTS is_active boolean NOT NULL DEFAULT true"
        )
    for table in _ALL:
        op.execute(
            f"ALTER TABLE onboard.{table} ADD COLUMN IF NOT EXISTS deactivated_at timestamptz"
        )

    op.execute(
        """
CREATE OR REPLACE FUNCTION onboard.set_deactivated_at() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.is_active THEN
    NEW.deactivated_at = NULL;
  ELSIF TG_OP = 'INSERT' THEN
    NEW.deactivated_at = COALESCE(NEW.deactivated_at, now());
  ELSIF OLD.is_active THEN
    NEW.deactivated_at = now();
  ELSE
    NEW.deactivated_at = COALESCE(OLD.deactivated_at, now());
  END IF;
  RETURN NEW;
END;
$$
"""
    )
    for table in _ALL:
        op.execute(f"DROP TRIGGER IF EXISTS {table}_set_deactivated_at ON onboard.{table}")
        op.execute(
            f"CREATE TRIGGER {table}_set_deactivated_at BEFORE INSERT OR UPDATE ON onboard.{table} "
            "FOR EACH ROW EXECUTE FUNCTION onboard.set_deactivated_at()"
        )
        # Rows that were already inactive get their date from the trigger (now(): the database
        # does not know when they were switched off). Before the constraint, which they would break.
        op.execute(
            f"UPDATE onboard.{table} SET deactivated_at = now() "
            "WHERE NOT is_active AND deactivated_at IS NULL"
        )
        op.execute(f"ALTER TABLE onboard.{table} DROP CONSTRAINT IF EXISTS {table}_deactivated_ck")
        op.execute(
            f"ALTER TABLE onboard.{table} ADD CONSTRAINT {table}_deactivated_ck "
            "CHECK (is_active = (deactivated_at IS NULL))"
        )


def downgrade() -> None:
    for table in _NEW_IS_ACTIVE:
        op.execute(f"DELETE FROM onboard.{table} WHERE NOT is_active")
    for table in _ALL:
        op.execute(f"ALTER TABLE onboard.{table} DROP CONSTRAINT IF EXISTS {table}_deactivated_ck")
        op.execute(f"DROP TRIGGER IF EXISTS {table}_set_deactivated_at ON onboard.{table}")
    op.execute("DROP FUNCTION IF EXISTS onboard.set_deactivated_at()")
    for table in _ALL:
        op.execute(f"ALTER TABLE onboard.{table} DROP COLUMN IF EXISTS deactivated_at")
    for table in _NEW_IS_ACTIVE:
        op.execute(f"ALTER TABLE onboard.{table} DROP COLUMN IF EXISTS is_active")
