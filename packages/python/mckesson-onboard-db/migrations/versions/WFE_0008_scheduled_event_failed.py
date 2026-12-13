# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema change to the real database.

A scheduled event that cannot be raised is marked ``failed`` and no longer blocks the ones after it.

``deliver_due`` raises the due events one at a time, oldest first. One that always fails (an event
type that was removed, a case that no longer takes it) used to stop every later event from being
delivered. It is now set aside as ``failed`` with the reason (the error type, never its message),
and the next one is delivered. The status check gains that value.

Downgrade turns the ``failed`` rows back into ``scheduled`` (the old check cannot hold them) and
drops the column.

Revision ID: WFE_0008
Revises: WFE_0007
"""

from alembic import op

revision = "WFE_0008"
down_revision = "WFE_0007"
branch_labels = None
depends_on = None

_UPGRADE = [
    "ALTER TABLE runtime.scheduled_event ADD COLUMN failure_reason text",
    "ALTER TABLE runtime.scheduled_event DROP CONSTRAINT scheduled_event_status_ck",
    "ALTER TABLE runtime.scheduled_event ADD CONSTRAINT scheduled_event_status_ck CHECK (status IN ('scheduled', 'delivered', 'cancelled', 'failed'))",
    "ALTER TABLE runtime.scheduled_event ADD CONSTRAINT scheduled_event_failure_ck CHECK ((status = 'failed') = (failure_reason IS NOT NULL))",
]

_DOWNGRADE = [
    "ALTER TABLE runtime.scheduled_event DROP CONSTRAINT scheduled_event_failure_ck",
    "UPDATE runtime.scheduled_event SET status = 'scheduled', failure_reason = NULL WHERE status = 'failed'",
    "ALTER TABLE runtime.scheduled_event DROP CONSTRAINT scheduled_event_status_ck",
    "ALTER TABLE runtime.scheduled_event ADD CONSTRAINT scheduled_event_status_ck CHECK (status IN ('scheduled', 'delivered', 'cancelled'))",
    "ALTER TABLE runtime.scheduled_event DROP COLUMN failure_reason",
]


def upgrade() -> None:
    for stmt in _UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in _DOWNGRADE:
        op.execute(stmt)
