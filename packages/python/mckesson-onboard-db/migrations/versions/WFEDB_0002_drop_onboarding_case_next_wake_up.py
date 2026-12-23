"""Database migration (Alembic), not a test: changes the real database structure.

Drops ``runtime.onboarding_case.next_wake_up`` and its index ``onboarding_case_due`` (step A of
``docs/TODO/wf-engine-db-cleanup.html``, the second column).

The column held the time the old scheduler would wake the case. Temporal timers replaced that
scheduler (ADR-0010): a timed step schedules an event (``runtime.scheduled_event``), and the event
makes the case due. ``claim_next`` (``app/runtime/claim.py``) decides what is due from the inbox
alone and never read the column; no code wrote it. Only the integration tests set it.

Idempotent (``IF EXISTS`` / ``IF NOT EXISTS``): the workflow-release retry job replays later
revisions. The downgrade restores the column and the index, empty.

Revision ID: WFEDB_0002
Revises: WFEDB_0001
"""

from alembic import op

revision = "WFEDB_0002"
down_revision = "WFEDB_0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DROP INDEX IF EXISTS runtime.onboarding_case_due")
    op.execute("ALTER TABLE runtime.onboarding_case DROP COLUMN IF EXISTS next_wake_up")


def downgrade() -> None:
    op.execute(
        "ALTER TABLE runtime.onboarding_case ADD COLUMN IF NOT EXISTS next_wake_up timestamptz"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS onboarding_case_due ON runtime.onboarding_case (next_wake_up) "
        "WHERE next_wake_up IS NOT NULL"
    )
