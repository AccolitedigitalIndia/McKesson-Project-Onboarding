# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema change to the real database.

A task can be given to one person.

A task was addressed only to a role (``for_role``, ``for_user_type``): everyone who holds the role
sees it. A ``create_task`` action may now ask for round-robin assignment (``assign_round_robin``, a
role key); the sender picks the person of that role who was given a task least recently and stores
them here, so the task is theirs. A task nobody was picked for (no one holds the role) keeps
``for_user_uid`` null and stays addressed to its role, as before.

* ``for_user_uid``: the internal user the task is given to (``onboard.user``), or null.

What the database enforces: the user exists. Existing tasks have no person, which is allowed. A
partial index serves the "who was given a task least recently" lookup and a person's own list.

The downgrade drops the index and the column; who a task was given to is lost.

Revision ID: WFE_0010
Revises: WFR_0002
"""

from alembic import op

revision = "WFE_0010"
down_revision = "WFR_0002"
branch_labels = None
depends_on = None

_UPGRADE = [
    'ALTER TABLE runtime.task ADD COLUMN for_user_uid uuid REFERENCES onboard."user" (uid)',
    "CREATE INDEX task_for_user_uid_created_at_idx ON runtime.task (for_user_uid, created_at DESC) "
    "WHERE for_user_uid IS NOT NULL",
]

_DOWNGRADE = [
    "DROP INDEX runtime.task_for_user_uid_created_at_idx",
    "ALTER TABLE runtime.task DROP COLUMN for_user_uid",
]


def upgrade() -> None:
    for statement in _UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in _DOWNGRADE:
        op.execute(statement)
