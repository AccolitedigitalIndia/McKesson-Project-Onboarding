"""Database migration (Alembic), not a test: applies this schema change to the real database.

onboard.user_addon_info: ``invitation_bounced_at``, ``invitation_bounce_event_id``,
``invitation_bounce_cleared_at``

Okta reports a bounced invitation email (event ``system.email.delivery``, reason ``bounce``) to the
Okta event hook in bff-customer, which records it through the user-service (MPL-348). Only the
latest bounce is kept: when it happened and Okta's event id (the reference that finds the event in
Okta's System Log). The bounced address itself is not stored again: it is the user's email.

``invitation_bounce_cleared_at`` is when a new invitation email last cleared the bounce. A bounce
that happened before it belongs to an earlier email (an Okta retry arriving late) and is ignored.

All three columns are nullable: null means no bounce has been reported (or cleared).

Revision ID: 0010
Revises: 0009
"""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE onboard.user_addon_info "
        "ADD COLUMN IF NOT EXISTS invitation_bounced_at timestamptz, "
        "ADD COLUMN IF NOT EXISTS invitation_bounce_event_id text, "
        "ADD COLUMN IF NOT EXISTS invitation_bounce_cleared_at timestamptz"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE onboard.user_addon_info "
        "DROP COLUMN IF EXISTS invitation_bounce_cleared_at, "
        "DROP COLUMN IF EXISTS invitation_bounce_event_id, "
        "DROP COLUMN IF EXISTS invitation_bounced_at"
    )
