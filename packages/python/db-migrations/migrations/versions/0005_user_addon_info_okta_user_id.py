"""Database migration (Alembic), not a test: applies this schema change to the real database.

onboard.user_addon_info: ``okta_user_id``

The Okta user id (``00u...``) of an invited customer was only ever logged; nothing stored it.
The column is nullable (a row exists before Okta has been called) and unique where set, so one
Okta account cannot be linked to two portal users.

Revision ID: 0005
Revises: 0004
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE onboard.user_addon_info ADD COLUMN okta_user_id text")
    op.execute(
        "CREATE UNIQUE INDEX user_addon_info_okta_user_id_idx ON onboard.user_addon_info "
        "(okta_user_id) WHERE okta_user_id IS NOT NULL"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS onboard.user_addon_info_okta_user_id_idx")
    op.execute("ALTER TABLE onboard.user_addon_info DROP COLUMN IF EXISTS okta_user_id")
