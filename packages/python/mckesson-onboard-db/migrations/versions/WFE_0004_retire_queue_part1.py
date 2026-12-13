# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema change to the real database.

Retire ``config.queue``, part 1: a task is addressed by who it is for, not by a queue.

A queue is only the list a person sees in the screen: the tasks addressed to them or to their roles.
Nothing in the system needs a stored queue. A task says who it is for (``for_role`` and
``for_user_type``, WFE_0003) and how urgent it is (``priority``); a ``create_task`` action of a step
carries the same two settings, and ``priority``, in its ``params``.

This part prepares the data and loosens the schema. It changes no behaviour of the code that exists
today, which still sets ``queue_uid``; a part 2 (not written yet; WFE_0005 is the handoff
milestones) drops the column and the table once the code no longer reads them.

* Every ``create_task`` action that has no ``role`` / ``user_type`` / ``priority`` in its ``params``
  gets them from its queue: ``role`` is the queue key (the same placeholder the seeds used), the
  user type is ``external`` for the two customer queues (``customer_documents``, ``customer_tasks``)
  and ``internal`` for every other, and ``priority`` is the queue's ``priority_weight``. Existing
  values are kept.
* Every task with no ``for_role`` gets the same from its queue, so the list by role finds it.
* ``queue_uid`` may be empty on an action, an outbox row and a task, and an action no longer needs
  one (the checks ``workflow_step_action_action_type_ck3`` and ``outbox_action_action_type_ck3``).
* ``config.escalation_mapping`` is dropped, and so are ``assigned_queue_uid`` of exceptions and of
  change requests: nothing wrote or read them.
* The open-task index follows the new address: role, priority, due time.

The queue's calendar (``config.queue.calendar_uid``) is not moved: nothing read it.

The downgrade puts the schema back (the columns, the checks, the table, its index) and refuses if a
task, an action or an outbox row has no queue (they were made after this migration): the
``NOT NULL`` could not be set again. What the dropped table and columns held is lost.

Revision ID: WFE_0004
Revises: WFE_0003
"""

from alembic import op

revision = "WFE_0004"
down_revision = "WFE_0003"
branch_labels = None
depends_on = None

_EXTERNAL_QUEUES = "('customer_documents', 'customer_tasks')"

_UPGRADE = [
    # what an action says about who it is for and how urgent it is, taken from its queue
    f"""
UPDATE config.workflow_step_action a
SET params = jsonb_build_object(
        'role', q.queue_key,
        'user_type', CASE WHEN q.queue_key IN {_EXTERNAL_QUEUES} THEN 'external' ELSE 'internal' END,
        'priority', q.priority_weight
    ) || a.params
FROM config.queue q
WHERE a.queue_uid = q.uid AND a.action_type = 'create_task'
""",
    # the same for the tasks that exist (both or neither: task_for_role_and_user_type_ck)
    f"""
UPDATE runtime.task t
SET for_role = q.queue_key,
    for_user_type = CASE WHEN q.queue_key IN {_EXTERNAL_QUEUES} THEN 'external' ELSE 'internal' END
FROM config.queue q
WHERE t.queue_uid = q.uid AND t.for_role IS NULL AND t.for_user_type IS NULL
""",
    "ALTER TABLE config.workflow_step_action DROP CONSTRAINT workflow_step_action_action_type_ck3",
    "ALTER TABLE runtime.outbox_action DROP CONSTRAINT outbox_action_action_type_ck3",
    "ALTER TABLE runtime.task ALTER COLUMN queue_uid DROP NOT NULL",
    "DROP INDEX runtime.task_queue_open",
    "CREATE INDEX task_open ON runtime.task (for_role, priority DESC, due_at) WHERE status IN ('open', 'in_progress')",
    # the answers a person may choose from when completing the task (retry, ignore ...), from the action
    "ALTER TABLE runtime.task ADD COLUMN answers jsonb",
    "DROP TABLE config.escalation_mapping",
    "ALTER TABLE runtime.exception_instance DROP COLUMN assigned_queue_uid",
    "ALTER TABLE runtime.change_request DROP COLUMN assigned_queue_uid",
]

_DOWNGRADE = [
    "ALTER TABLE runtime.task DROP COLUMN answers",
    "ALTER TABLE runtime.change_request ADD COLUMN assigned_queue_uid uuid",
    "ALTER TABLE runtime.change_request ADD CONSTRAINT change_request_assigned_queue_uid_fk FOREIGN KEY (assigned_queue_uid) REFERENCES config.queue (uid)",
    "ALTER TABLE runtime.exception_instance ADD COLUMN assigned_queue_uid uuid",
    "ALTER TABLE runtime.exception_instance ADD CONSTRAINT exception_instance_assigned_queue_uid_fk FOREIGN KEY (assigned_queue_uid) REFERENCES config.queue (uid)",
    r"""
CREATE TABLE config.escalation_mapping (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  queue_uid                      uuid NOT NULL,
  level                          smallint NOT NULL DEFAULT 1,
  after_minutes                  integer NOT NULL DEFAULT 0,
  escalate_to_role               text NOT NULL,
  CONSTRAINT escalation_mapping_pk PRIMARY KEY (uid),
  CONSTRAINT escalation_mapping_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT escalation_mapping_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT escalation_mapping_queue_uid_fk FOREIGN KEY (queue_uid) REFERENCES config.queue (uid),
  CONSTRAINT escalation_mapping_queue_level_uk UNIQUE (queue_uid, level),
  CONSTRAINT escalation_mapping_after_minutes_ck CHECK (after_minutes >= 0),
  CONSTRAINT escalation_mapping_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    "DROP INDEX runtime.task_open",
    "CREATE INDEX task_queue_open ON runtime.task (queue_uid, priority DESC, due_at) WHERE status IN ('open', 'in_progress')",
    "ALTER TABLE runtime.task ALTER COLUMN queue_uid SET NOT NULL",
    "ALTER TABLE runtime.outbox_action ADD CONSTRAINT outbox_action_action_type_ck3 CHECK (action_type <> 'create_task' OR queue_uid IS NOT NULL)",
    "ALTER TABLE config.workflow_step_action ADD CONSTRAINT workflow_step_action_action_type_ck3 CHECK (action_type <> 'create_task' OR queue_uid IS NOT NULL)",
]

_GUARD = """
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM runtime.task WHERE queue_uid IS NULL)
     OR EXISTS (SELECT 1 FROM runtime.outbox_action WHERE action_type = 'create_task' AND queue_uid IS NULL)
     OR EXISTS (SELECT 1 FROM config.workflow_step_action WHERE action_type = 'create_task' AND queue_uid IS NULL) THEN
    RAISE EXCEPTION 'Cannot downgrade WFE_0004: a task, an action or an outbox row has no queue (it was made after this migration)';
  END IF;
END
$$
"""


def upgrade() -> None:
    for statement in _UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    op.execute(_GUARD)
    for statement in _DOWNGRADE:
        op.execute(statement)
