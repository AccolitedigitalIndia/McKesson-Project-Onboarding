"""Database migration (Alembic), not a test: applies this data change to the real database.

The Step 1 clock (MPL-1067 AC6)

Adds the reference rows the runner needs to record the Step 1 clock on a case: one clock
(``step1_time``) and five milestones. The runner writes ``runtime.sla_clock_event`` rows for them
(start when Step 1 starts, pause when the case is put on hold or postponed, start again when it is
resumed, stop when Sales releases the case or it is cancelled). The clock is recorded only: it has
no target, so it never schedules a warning or a breach, and no SLA status is shown (Release 1).

These are reference rows, not a workflow version: a published version cannot be changed, and the
runner records this clock itself (``app/repository/step1_clock.py``).

The insert is guarded (``ON CONFLICT DO NOTHING``), so running it twice changes nothing. The
downgrade removes exactly these rows and refuses while a case has recorded events for them.

Revision ID: CLOCK_0001
Revises: MK203_0001
"""

import sqlalchemy as sa
from alembic import op

revision = "CLOCK_0001"
down_revision = "MK203_0001"
branch_labels = None
depends_on = None

_SYSTEM = "ffffffff-ffff-ffff-ffff-ffffffffffff"
_CLOCK = "step1_time"
_MILESTONES = [
    ("step1_started", "Step 1 started"),
    ("step1_paused", "Step 1 paused (case on hold or postponed)"),
    ("step1_resumed", "Step 1 resumed"),
    ("step1_released", "Step 1 released by Sales"),
    ("step1_cancelled", "Step 1 ended by a cancel"),
]


def upgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "INSERT INTO config.sla_clock (created_by, updated_by, clock_key, name, description) "
            "VALUES (:sys, :sys, :k, 'Step 1 time', "
            "'Time from the start event to the release by Sales. Recorded only.') "
            "ON CONFLICT DO NOTHING"
        ),
        {"sys": _SYSTEM, "k": _CLOCK},
    )
    for key, name in _MILESTONES:
        bind.execute(
            sa.text(
                "INSERT INTO config.sla_milestone (created_by, updated_by, milestone_key, "
                "clock_uid, name) "
                "SELECT :sys, :sys, :m, c.uid, :n FROM config.sla_clock c WHERE c.clock_key = :k "
                "ON CONFLICT DO NOTHING"
            ),
            {"sys": _SYSTEM, "k": _CLOCK, "m": key, "n": name},
        )


def downgrade() -> None:
    bind = op.get_bind()
    keys = [k for k, _ in _MILESTONES]
    used = bind.execute(
        sa.text(
            "SELECT count(*) FROM runtime.sla_clock_event e "
            "JOIN config.sla_milestone m ON m.uid = e.sla_milestone_uid "
            "WHERE m.milestone_key = ANY(:keys)"
        ),
        {"keys": keys},
    ).scalar_one()
    if used:
        raise RuntimeError(
            f"Cannot downgrade CLOCK_0001: {used} recorded clock event(s) use its milestones"
        )
    bind.execute(
        sa.text("DELETE FROM config.sla_milestone WHERE milestone_key = ANY(:keys)"), {"keys": keys}
    )
    bind.execute(sa.text("DELETE FROM config.sla_clock WHERE clock_key = :k"), {"k": _CLOCK})
