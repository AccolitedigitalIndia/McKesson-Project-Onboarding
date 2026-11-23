"""Database migration (Alembic), not a test: applies this schema change to the real database.

onboard.user_addon_info: ``okta_user_id``

The Okta user id (``00u...``) of an invited customer was only ever logged; nothing stored it.
The column is nullable (a row exists before Okta has been called) and unique where set, so one
Okta account cannot be linked to two portal users.

Re-runnable on purpose: a database that applied this change under its earlier number (it was
``0005`` before ``0005_user_tenant`` landed) already has the column and the index, and this must not
fail on them.

Revision ID: 0006
Revises: 0005
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE onboard.user_addon_info ADD COLUMN IF NOT EXISTS okta_user_id text")
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS user_addon_info_okta_user_id_idx "
        "ON onboard.user_addon_info "
        "(okta_user_id) WHERE okta_user_id IS NOT NULL"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS onboard.user_addon_info_okta_user_id_idx")
    op.execute("ALTER TABLE onboard.user_addon_info DROP COLUMN IF EXISTS okta_user_id")
