# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema change to the real database.

A case can have a person who owns it, and an event can assign them.

``owner_user_uid`` on ``runtime.onboarding_case`` is the internal user who works the case (the
Onboarding Specialist a team lead assigns). It may be empty: a case starts with no owner. It is a
person, unlike ``owning_tenant_uid``, which is the internal tenant that works the cases. The new
``assign_owner`` action type sets it.

Downgrade removes the column and turns the ``assign_owner`` rows of ``event_prerequisite_action``
away (the old check cannot hold them).

Revision ID: WFE_0007
Revises: WFE_0006
"""

from alembic import op

revision = "WFE_0007"
down_revision = "WFE_0006"
branch_labels = None
depends_on = None

_OLD = "'create_tenant', 'create_onboarding', 'create_user', 'create_account', 'record_values', 'record_decision', 'record_document', 'add_external_ref', 'record_identifier', 'record_value_check', 'restart_step'"
_NEW = _OLD + ", 'assign_owner'"

_UPGRADE = [
    "ALTER TABLE runtime.onboarding_case ADD COLUMN owner_user_uid uuid",
    'ALTER TABLE runtime.onboarding_case ADD CONSTRAINT onboarding_case_owner_user_uid_fk FOREIGN KEY (owner_user_uid) REFERENCES onboard."user" (uid)',
    "CREATE INDEX onboarding_case_owner_user_uid_idx ON runtime.onboarding_case (owner_user_uid)",
    "ALTER TABLE config.event_prerequisite_action DROP CONSTRAINT event_prerequisite_action_action_type_ck",
    f"ALTER TABLE config.event_prerequisite_action ADD CONSTRAINT event_prerequisite_action_action_type_ck CHECK (action_type IN ({_NEW}))",
]

_DOWNGRADE = [
    "DELETE FROM config.event_prerequisite_action WHERE action_type = 'assign_owner'",
    "ALTER TABLE config.event_prerequisite_action DROP CONSTRAINT event_prerequisite_action_action_type_ck",
    f"ALTER TABLE config.event_prerequisite_action ADD CONSTRAINT event_prerequisite_action_action_type_ck CHECK (action_type IN ({_OLD}))",
    "DROP INDEX runtime.onboarding_case_owner_user_uid_idx",
    "ALTER TABLE runtime.onboarding_case DROP CONSTRAINT onboarding_case_owner_user_uid_fk",
    "ALTER TABLE runtime.onboarding_case DROP COLUMN owner_user_uid",
]


def upgrade() -> None:
    for stmt in _UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in _DOWNGRADE:
        op.execute(stmt)
