# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema change to the real database.

A task made for a person says which role and which kind of user it is for.

``create_task`` in a workflow definition now carries ``role`` (the user role, such as
``onboarding_specialist``) and ``user_type`` (``internal`` for McKesson staff, ``external`` for the
customer's users). The task keeps both, so a list can offer a person the tasks of their role and
their kind of user:

* ``for_role``: the role, a key like the ones of ``onboard.auth_group``.
* ``for_user_type``: ``internal`` or ``external``.

What the database enforces: the user type is one of the two, and a task has both or neither (a
role without a user type is ambiguous: the same role name can exist on both sides). Tasks that
already exist have neither, which is allowed: they were made before the settings existed, and
their queue (``config.queue.roles``) still says who works them.

The downgrade drops both columns; which role a task was for is lost.

Revision ID: WFE_0003
Revises: WFE_0002
"""

from alembic import op

revision = "WFE_0003"
down_revision = "WFE_0002"
branch_labels = None
depends_on = None

_UPGRADE = [
    "ALTER TABLE runtime.task ADD COLUMN for_role text",
    "ALTER TABLE runtime.task ADD COLUMN for_user_type text",
    "ALTER TABLE runtime.task ADD CONSTRAINT task_for_user_type_ck "
    "CHECK (for_user_type IS NULL OR for_user_type IN ('internal', 'external'))",
    "ALTER TABLE runtime.task ADD CONSTRAINT task_for_role_ck "
    "CHECK (for_role IS NULL OR for_role ~ '^[a-z][a-z0-9_.]*$')",
    "ALTER TABLE runtime.task ADD CONSTRAINT task_for_role_and_user_type_ck "
    "CHECK ((for_role IS NULL) = (for_user_type IS NULL))",
]

_DOWNGRADE = [
    "ALTER TABLE runtime.task DROP CONSTRAINT task_for_role_and_user_type_ck",
    "ALTER TABLE runtime.task DROP CONSTRAINT task_for_role_ck",
    "ALTER TABLE runtime.task DROP CONSTRAINT task_for_user_type_ck",
    "ALTER TABLE runtime.task DROP COLUMN for_user_type",
    "ALTER TABLE runtime.task DROP COLUMN for_role",
]


def upgrade() -> None:
    for statement in _UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in _DOWNGRADE:
        op.execute(statement)
