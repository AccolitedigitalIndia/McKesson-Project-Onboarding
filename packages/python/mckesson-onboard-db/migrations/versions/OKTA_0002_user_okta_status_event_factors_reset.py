# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema change to the real database.

onboard.user_okta_status_event.factors_reset_at (MPL344-D1)

bff-customer resets a reactivated person's Okta factors when it handles an ``activate`` event
that took a ``disabled`` user back. This column holds when that reset was done, so a later
redelivery of the same event (for example a manual replay from Okta's console) does not reset
again and wipe a passkey the person has set up since. ``NULL``: not done yet, or not a reactivation.

A separate revision (not an edit of ``OKTA_0001``) so a database that already applied ``OKTA_0001``
gets the column by ``upgrade head``. The downgrade drops the column and the information in it.

Revision ID: OKTA_0002
Revises: OKTA_0001
"""

from alembic import op

revision = "OKTA_0002"
down_revision = "OKTA_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE onboard.user_okta_status_event ADD COLUMN factors_reset_at timestamptz")


def downgrade() -> None:
    op.execute("ALTER TABLE onboard.user_okta_status_event DROP COLUMN factors_reset_at")
