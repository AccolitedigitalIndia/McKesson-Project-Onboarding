"""Database migration (Alembic), not a test: applies this schema change to the real database.

A cancelled case can be moved to the trash.

``trashed_at`` on ``runtime.onboarding_case`` is when someone moved the case to the trash; empty
means it is not in the trash. It only hides the case from the Workflow Runner's list: the case, its
tasks, events, decisions and status history all stay, and the case stays cancelled. Restoring a case
empties the column again.

Downgrade removes the column. Both steps are safe to repeat: the release retry Job stamps the
database back to the revision before WFR_0001 and upgrades again, which runs this revision a second
time on a database that already has the column.

Revision ID: WFE_0009
Revises: WFR_0001
"""

from alembic import op

revision = "WFE_0009"
down_revision = "WFR_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE runtime.onboarding_case ADD COLUMN IF NOT EXISTS trashed_at timestamptz"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE runtime.onboarding_case DROP COLUMN IF EXISTS trashed_at")
