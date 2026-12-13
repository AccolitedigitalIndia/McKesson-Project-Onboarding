# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema change to the real database.

A restarted step cancels the events it had scheduled, and an ended case cancels what was not yet done.

``restart_step`` starts a new run of a step. The reminders and expiries the earlier run scheduled
(``runtime.scheduled_event``) must not arrive during the new run, so the restart marks the ones not
yet delivered as ``cancelled`` (the row stays, as the record of what was asked for). The status
check gains that value.

A case that ends (cancelled: the engine's name for terminated) also leaves actions queued in
``runtime.outbox_action`` that were not sent yet. They become ``cancelled`` and are never sent.

Downgrade deletes the cancelled scheduled events (the old check cannot hold them), sets the cancelled
outbox actions to ``failed``, then restores both checks.

Revision ID: WFE_0006
Revises: WFE_0005
"""

from alembic import op

revision = "WFE_0006"
down_revision = "WFE_0005"
branch_labels = None
depends_on = None

_UPGRADE = [
    "ALTER TABLE runtime.scheduled_event DROP CONSTRAINT scheduled_event_status_ck",
    "ALTER TABLE runtime.scheduled_event ADD CONSTRAINT scheduled_event_status_ck CHECK (status IN ('scheduled', 'delivered', 'cancelled'))",
    "ALTER TABLE runtime.outbox_action DROP CONSTRAINT outbox_action_status_ck",
    "ALTER TABLE runtime.outbox_action ADD CONSTRAINT outbox_action_status_ck CHECK (status IN ('pending', 'processing', 'sent', 'done', 'failed', 'dead_letter', 'cancelled'))",
]

_DOWNGRADE = [
    "UPDATE runtime.outbox_action SET status = 'failed' WHERE status = 'cancelled'",
    "ALTER TABLE runtime.outbox_action DROP CONSTRAINT outbox_action_status_ck",
    "ALTER TABLE runtime.outbox_action ADD CONSTRAINT outbox_action_status_ck CHECK (status IN ('pending', 'processing', 'sent', 'done', 'failed', 'dead_letter'))",
    "DELETE FROM runtime.scheduled_event WHERE status = 'cancelled'",
    "ALTER TABLE runtime.scheduled_event DROP CONSTRAINT scheduled_event_status_ck",
    "ALTER TABLE runtime.scheduled_event ADD CONSTRAINT scheduled_event_status_ck CHECK (status IN ('scheduled', 'delivered'))",
]


def upgrade() -> None:
    for stmt in _UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in _DOWNGRADE:
        op.execute(stmt)
