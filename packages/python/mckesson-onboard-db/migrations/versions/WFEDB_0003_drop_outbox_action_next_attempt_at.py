"""Database migration (Alembic), not a test: changes the real database structure.

Drops ``runtime.outbox_action.next_attempt_at`` and its index ``outbox_action_due`` (step B of
``docs/TODO/wf-engine-db-cleanup.html``).

The column was the back-off of the old executor loop: a failed row was claimed again only when it
had passed. In the deployed runner Temporal runs each action (``claim_one``, which never looked at
the column) and its retry policy decides when. The column stays meaningful only to the one-shot
driver ``scan_outbox`` (tests and local runs), which now sends a failed row again at the next scan.

Idempotent (``IF EXISTS`` / ``IF NOT EXISTS``): the workflow-release retry job replays later
revisions. The downgrade restores the column (``NOT NULL DEFAULT now()``, so every row is due) and
the index.

Revision ID: WFEDB_0003
Revises: WFEDB_0002
"""

from alembic import op

revision = "WFEDB_0003"
down_revision = "WFEDB_0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DROP INDEX IF EXISTS runtime.outbox_action_due")
    op.execute("ALTER TABLE runtime.outbox_action DROP COLUMN IF EXISTS next_attempt_at")


def downgrade() -> None:
    op.execute(
        "ALTER TABLE runtime.outbox_action "
        "ADD COLUMN IF NOT EXISTS next_attempt_at timestamptz NOT NULL DEFAULT now()"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS outbox_action_due ON runtime.outbox_action (next_attempt_at) "
        "WHERE status IN ('pending', 'failed')"
    )
