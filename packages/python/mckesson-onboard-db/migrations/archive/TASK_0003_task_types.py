# ruff: noqa: E501
"""Database migration (Alembic), not a test: task types and the unassigned-task alert.

Staff task assignment, phase 4. A department task waits in the department team lead's queue until
the lead assigns it. How long it may wait is set per **task type**:

* ``config.task_type``: a type of task of one department, found by the role and the title of the
  task when it is created (``match_title`` is an SQL LIKE pattern; the longest pattern that matches
  wins). ``assign_within_minutes`` is how long the task may stay unassigned before the lead is
  alerted, ``repeat_every_minutes`` how often the alert repeats until it is assigned, and
  ``business_hours_only`` counts both in the working time of the ``mckesson_business`` calendar.
  The table is edited in the configurator (``/configurator/task-types``); a changed row is used by
  tasks created from then on and by the alerts of open tasks.
* ``runtime.task.unassigned_alert_at`` / ``unassigned_alert_count``: when the lead was last alerted
  and how many times (the staff screens show it; a new assignment resets both).
* ``runtime.task.unassigned_since``: when the task was last put back in the lead's queue (NULL: it
  never was, the SLA counts from ``created_at``), so a re-queued task gets a fresh SLA clock.
* ``runtime.task.lead_assigned``: true when a team lead gave the task to a person by hand. Only those
  tasks go back to the lead's queue when the person leaves (round-robin tasks are not touched).

No type is seeded here: TASK_0004 seeds the defaults (from the 7 steps of workflow v2.1, with the SLAs
agreed on 2026-12-18) where the workflow releases are applied, and gives the open tasks their type.

Revision ID: TASK_0003
Revises: TASK_0002
"""

from alembic import op

revision = "TASK_0003"
down_revision = "TASK_0002"
branch_labels = None
depends_on = None

_TABLE = """
CREATE TABLE config.task_type (
  uid                   uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at            timestamptz NOT NULL DEFAULT now(),
  updated_at            timestamptz NOT NULL DEFAULT now(),
  created_by            uuid NOT NULL,
  updated_by            uuid NOT NULL,
  retention_days        integer,
  code                  text NOT NULL,
  name                  text NOT NULL,
  department            text NOT NULL,
  match_title           text,
  assign_within_minutes integer NOT NULL,
  repeat_every_minutes  integer NOT NULL,
  business_hours_only   boolean NOT NULL DEFAULT true,
  enabled               boolean NOT NULL DEFAULT true,
  CONSTRAINT task_type_pk PRIMARY KEY (uid),
  CONSTRAINT task_type_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT task_type_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT task_type_code_uk UNIQUE (code),
  CONSTRAINT task_type_code_ck CHECK (code ~ '^[a-z0-9_]+$'),
  CONSTRAINT task_type_department_ck CHECK (department IN ('credit', 'mdm', 'gpo', 'technology', 'customer_success')),
  CONSTRAINT task_type_assign_within_ck CHECK (assign_within_minutes > 0),
  CONSTRAINT task_type_repeat_ck CHECK (repeat_every_minutes > 0)
)
"""


def upgrade() -> None:
    op.execute(_TABLE)
    op.execute("ALTER TABLE runtime.task ADD COLUMN IF NOT EXISTS unassigned_alert_at timestamptz")
    op.execute(
        "ALTER TABLE runtime.task ADD COLUMN IF NOT EXISTS unassigned_alert_count integer NOT NULL DEFAULT 0"
    )
    op.execute("ALTER TABLE runtime.task ADD COLUMN IF NOT EXISTS unassigned_since timestamptz")
    op.execute(
        "ALTER TABLE runtime.task ADD COLUMN IF NOT EXISTS lead_assigned boolean NOT NULL DEFAULT false"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE runtime.task DROP COLUMN IF EXISTS lead_assigned")
    op.execute("ALTER TABLE runtime.task DROP COLUMN IF EXISTS unassigned_since")
    op.execute("ALTER TABLE runtime.task DROP COLUMN IF EXISTS unassigned_alert_count")
    op.execute("ALTER TABLE runtime.task DROP COLUMN IF EXISTS unassigned_alert_at")
    op.execute("DROP TABLE IF EXISTS config.task_type")
