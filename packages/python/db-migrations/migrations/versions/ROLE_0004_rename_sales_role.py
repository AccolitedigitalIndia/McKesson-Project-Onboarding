"""Database migration (Alembic), not a test: applies this data change to the real database.

Rename the role key sales.account_manager to bd.sales_ae

Only ``onboard.auth_group.group_name`` changes, on the same row: its ``uid`` stays, so everyone who
holds the role (``user_group``) and every permission it holds (``auth_group_permission``) keep it.
Its description, type and ``is_active`` are left as they are.

The upgrade stops, with a message, if there is no role ``sales.account_manager`` to rename or if
both ``sales.account_manager`` and ``bd.sales_ae`` exist (``group_name`` is unique, and merging two
roles is not this migration's job). Run on a database that already has ``bd.sales_ae`` and no
``sales.account_manager`` (a second run), it changes nothing. The downgrade renames it back, with
the same checks in the other direction.

The application reads roles by this key (the staff roles in the shared schemas, the permission
matrix, the mock staff and the dashboard routes) and uses ``bd.sales_ae`` from the same change as
this migration: deploy the two together. The older migrations' frozen copies (ROLE_0001, ROLE_0002,
ROLE_0003, CCD_0002) keep the name they ran with.

The revision id has the ROLE prefix so it never collides with a revision of another branch. If
another branch is merged first, point ``down_revision`` at that branch's head (a one-line change).

Author: Mehzabeen Malik

Revision ID: ROLE_0004
Revises: CCD_0002
"""

from alembic import op

revision = "ROLE_0004"
down_revision = "CCD_0002"
branch_labels = None
depends_on = None

_OLD = "sales.account_manager"
_NEW = "bd.sales_ae"


def _rename(old: str, new: str) -> None:
    # Both names are constants of this file, never input, so they are written into the statement.
    op.execute(
        f"""
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM onboard.auth_group WHERE group_name = '{new}') THEN
    IF EXISTS (SELECT 1 FROM onboard.auth_group WHERE group_name = '{old}') THEN
      RAISE EXCEPTION 'Cannot rename role {old} to {new}: both roles exist';
    END IF;
    RETURN; -- already renamed
  END IF;
  IF NOT EXISTS (SELECT 1 FROM onboard.auth_group WHERE group_name = '{old}') THEN
    RAISE EXCEPTION 'Cannot rename role {old} to {new}: there is no role {old}';
  END IF;
  UPDATE onboard.auth_group SET group_name = '{new}' WHERE group_name = '{old}';
END
$$
"""
    )


def upgrade() -> None:
    _rename(_OLD, _NEW)


def downgrade() -> None:
    _rename(_NEW, _OLD)
