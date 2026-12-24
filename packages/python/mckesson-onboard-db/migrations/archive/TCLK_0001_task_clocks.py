# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema change to the real database.

Per-task clocks (the deadline of one task, with an escalation when it runs out).

* ``runtime.scheduled_event.source_kind`` gains ``task_clock``: the event that a task's clock
  schedules. ``runtime.scheduled_event.status`` gains ``paused``, with ``paused_remaining_seconds``:
  a case put on hold stops the clock and keeps the time that was left; the resume starts it again.
* ``runtime.task.clock_name`` names the clock a task runs, so that completing the task can cancel
  the clock's pending event.

Downgrade turns paused clocks back into scheduled ones (due when the time left runs out from now),
turns task-clock rows into step actions, and drops the columns.

Revision ID: TCLK_0001
Revises: PWLOGIN_0003
"""

from alembic import op

revision = "TCLK_0001"
down_revision = "PWLOGIN_0003"
branch_labels = None
depends_on = None

_UPGRADE = [
    "ALTER TABLE runtime.scheduled_event ADD COLUMN IF NOT EXISTS paused_remaining_seconds double precision",
    "ALTER TABLE runtime.scheduled_event DROP CONSTRAINT IF EXISTS scheduled_event_status_ck",
    "ALTER TABLE runtime.scheduled_event ADD CONSTRAINT scheduled_event_status_ck CHECK (status IN ('scheduled', 'delivered', 'cancelled', 'failed', 'paused'))",
    "ALTER TABLE runtime.scheduled_event DROP CONSTRAINT IF EXISTS scheduled_event_paused_ck",
    "ALTER TABLE runtime.scheduled_event ADD CONSTRAINT scheduled_event_paused_ck CHECK ((status = 'paused') = (paused_remaining_seconds IS NOT NULL))",
    "ALTER TABLE runtime.scheduled_event DROP CONSTRAINT IF EXISTS scheduled_event_source_kind_ck",
    "ALTER TABLE runtime.scheduled_event ADD CONSTRAINT scheduled_event_source_kind_ck CHECK (source_kind IN ('step_action', 'sla_rule', 'sla_clock', 'task_clock'))",
    "ALTER TABLE runtime.task ADD COLUMN IF NOT EXISTS clock_name text",
]

_DOWNGRADE = [
    "ALTER TABLE runtime.task DROP COLUMN IF EXISTS clock_name",
    "UPDATE runtime.scheduled_event SET source_kind = 'step_action' WHERE source_kind = 'task_clock'",
    "ALTER TABLE runtime.scheduled_event DROP CONSTRAINT IF EXISTS scheduled_event_source_kind_ck",
    "ALTER TABLE runtime.scheduled_event ADD CONSTRAINT scheduled_event_source_kind_ck CHECK (source_kind IN ('step_action', 'sla_rule', 'sla_clock'))",
    "ALTER TABLE runtime.scheduled_event DROP CONSTRAINT IF EXISTS scheduled_event_paused_ck",
    "UPDATE runtime.scheduled_event SET status = 'scheduled', due_at = now() + make_interval(secs => paused_remaining_seconds) WHERE status = 'paused'",
    "ALTER TABLE runtime.scheduled_event DROP CONSTRAINT IF EXISTS scheduled_event_status_ck",
    "ALTER TABLE runtime.scheduled_event ADD CONSTRAINT scheduled_event_status_ck CHECK (status IN ('scheduled', 'delivered', 'cancelled', 'failed'))",
    "ALTER TABLE runtime.scheduled_event DROP COLUMN IF EXISTS paused_remaining_seconds",
]


def upgrade() -> None:
    for stmt in _UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in _DOWNGRADE:
        op.execute(stmt)
