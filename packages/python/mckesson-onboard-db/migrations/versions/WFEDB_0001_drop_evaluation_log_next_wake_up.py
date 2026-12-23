"""Database migration (Alembic), not a test: changes the real database structure.

Drops ``runtime.evaluation_log.next_wake_up`` (step A of ``docs/TODO/wf-engine-db-cleanup.html``).

The column recorded the time the old scheduler would wake the case next. Temporal timers replaced
that scheduler (ADR-0010); nothing reads the column and nothing writes it: the evaluation log insert
(``app/repository/writes.py``) does not name it, and the column is NULL on every row the runner
writes. The log is append-only, so no row is ever updated to set it.

Not touched: ``runtime.onboarding_case.next_wake_up`` and its index ``onboarding_case_due``. The
integration tests still set that column, and the decision in the document is to keep it until
Temporal has run in a cluster for a while (the old engine may be restored). It is dropped in a
later revision.

Idempotent (``IF EXISTS`` / ``IF NOT EXISTS``): the workflow-release retry job replays later
revisions.
The downgrade restores the column, empty (the dropped values were all NULL).

Revision ID: WFEDB_0001
Revises: WFR_0007
"""

from alembic import op

revision = "WFEDB_0001"
down_revision = "WFR_0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE runtime.evaluation_log DROP COLUMN IF EXISTS next_wake_up")


def downgrade() -> None:
    op.execute(
        "ALTER TABLE runtime.evaluation_log ADD COLUMN IF NOT EXISTS next_wake_up timestamptz"
    )
