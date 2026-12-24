"""Database migration (Alembic), not a test: changes the real database structure.

Adds ``config.event_definition.dedupe_rule`` (jsonb, NULL by default): what makes two events of this
type the same event. NULL means no rule: the ``dedupe_key`` the sender gave is used, as before, so
no existing event type changes.

The shape (checked by the runner when it reads the rule, and here only for the type of the value)::

    {"parts": ["event_type", "subject.ident", "status"], "on_duplicate": "ignore"}

``parts`` are the envelope fields that make the key; ``on_duplicate`` is ``ignore`` (the first event
is kept, the repeat is answered 200) or ``accept_as_correction`` (the repeat is stored as a new
event, with the key and a numeric suffix).

Idempotent (``IF EXISTS`` / ``IF NOT EXISTS``): the workflow-release retry job replays later
revisions. The downgrade drops the column and so the rules in it.

Revision ID: DEDUPE_0001
Revises: WFEDB_0003
"""

from alembic import op

revision = "DEDUPE_0001"
down_revision = "WFEDB_0003"
branch_labels = None
depends_on = None

CHECK = "event_definition_dedupe_rule_ck"


def upgrade() -> None:
    op.execute("ALTER TABLE config.event_definition ADD COLUMN IF NOT EXISTS dedupe_rule jsonb")
    op.execute(f"ALTER TABLE config.event_definition DROP CONSTRAINT IF EXISTS {CHECK}")
    op.execute(
        f"ALTER TABLE config.event_definition ADD CONSTRAINT {CHECK} "
        "CHECK (dedupe_rule IS NULL OR jsonb_typeof(dedupe_rule) = 'object')"
    )


def downgrade() -> None:
    op.execute(f"ALTER TABLE config.event_definition DROP CONSTRAINT IF EXISTS {CHECK}")
    op.execute("ALTER TABLE config.event_definition DROP COLUMN IF EXISTS dedupe_rule")
