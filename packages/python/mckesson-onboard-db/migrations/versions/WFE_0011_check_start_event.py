# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema and data change to the real database.

The start event gets its gate and the case gets its primary user (MPL-1061).

* The new action type ``check_start_event`` (the start event's shape, and the existing-customer gate)
  is allowed by ``event_prerequisite_action_action_type_ck``.
* ``runtime.onboarding_case.primary_user_uid``: the one external user who is the primary of the
  customer, set by S01's ``onboard.create_user``. It may be empty (a case starts with none).
* E01 (``salesforce.opportunity.secure_voc``) gets the row ``check_start_event`` at position 1;
  ``create_tenant`` moves to 2 and ``create_onboarding`` to 3 (moved last-first, because
  ``(event_definition_uid, position)`` is unique). The new row copies the approval of the
  ``create_tenant`` row it sits before. A database with no E01 rows (no release loaded) gets none.

The step can be repeated: it finds the rows by their type and does nothing once the check row exists.

Downgrade removes the check row, puts the two rows back at 1 and 2, drops the column and narrows the
check. The primary users it forgets are still the users of the tenant.

The old creation rows (record_values, add_external_ref, create_user, record_identifier, create_account):
a database that ran WFR_0001 holds them at positions 3 to 7, enabled. They are parked at 13 to 17 and
disabled, where a fresh load of the release puts them, so they never run beside S01's service calls.
Both states end the same.

There is no WFE_0010 (an earlier version of this change had one and it was dropped).

Revision ID: WFE_0011
Revises: PWLOGIN_0003
"""

from alembic import op

revision = "WFE_0011"
down_revision = "PWLOGIN_0003"
branch_labels = None
depends_on = None

SYSTEM = "ffffffff-ffff-ffff-ffff-ffffffffffff"
START_EVENT = "salesforce.opportunity.secure_voc"
_OLD = "'create_tenant', 'create_onboarding', 'create_user', 'create_account', 'record_values', 'record_decision', 'record_document', 'add_external_ref', 'record_identifier', 'record_value_check', 'restart_step', 'assign_owner'"
_NEW = _OLD + ", 'check_start_event'"
# The rows the start event used to make the records itself (S01 does it through the services now)
_CREATION_ROWS = (
    "'create_user', 'create_account', 'record_values', 'add_external_ref', 'record_identifier'"
)
_EVENT = f"(SELECT uid FROM config.event_definition WHERE event_type = '{START_EVENT}')"
_HAS_CHECK = f"EXISTS (SELECT 1 FROM config.event_prerequisite_action c WHERE c.event_definition_uid = {_EVENT} AND c.action_type = 'check_start_event')"


def _move(kind: str, old: int, new: int, *, only_without_check: bool) -> str:
    guard = f" AND NOT {_HAS_CHECK}" if only_without_check else ""
    return f"""UPDATE config.event_prerequisite_action SET position = {new}
        WHERE event_definition_uid = {_EVENT} AND action_type = '{kind}' AND position = {old}{guard}
        AND NOT EXISTS (SELECT 1 FROM config.event_prerequisite_action o
                        WHERE o.event_definition_uid = {_EVENT} AND o.position = {new})"""


UPGRADE = [
    "ALTER TABLE config.event_prerequisite_action DROP CONSTRAINT IF EXISTS event_prerequisite_action_action_type_ck",
    f"ALTER TABLE config.event_prerequisite_action ADD CONSTRAINT event_prerequisite_action_action_type_ck CHECK (action_type IN ({_NEW}))",
    'ALTER TABLE runtime.onboarding_case ADD COLUMN IF NOT EXISTS primary_user_uid uuid REFERENCES onboard."user" (uid)',
    # A database that ran WFR_0001 holds the old creation rows at 3 to 7, enabled: they would run
    # beside S01's service calls (duplicate users and accounts). Park them disabled at 13 to 17,
    # where a fresh release puts them. A fresh load has none at 3 to 7: nothing moves.
    f"""UPDATE config.event_prerequisite_action SET position = position + 10, enabled = false
        WHERE event_definition_uid = {_EVENT} AND action_type IN ({_CREATION_ROWS}) AND position BETWEEN 3 AND 7
        AND NOT {_HAS_CHECK}""",
    # last first: position 3 is free now, then 2
    _move("create_onboarding", 2, 3, only_without_check=True),
    _move("create_tenant", 1, 2, only_without_check=True),
    f"""INSERT INTO config.event_prerequisite_action
          (created_by, updated_by, event_definition_uid, position, action_type, params, enabled, status, approved_by, approved_at)
        SELECT '{SYSTEM}', '{SYSTEM}', t.event_definition_uid, 1, 'check_start_event', '{{}}'::jsonb, true, t.status, t.approved_by, t.approved_at
        FROM config.event_prerequisite_action t
        WHERE t.event_definition_uid = {_EVENT} AND t.action_type = 'create_tenant' AND t.position = 2
        AND NOT {_HAS_CHECK}""",
    # an edited row can block the moves above: stop, never leave E01 without its gate
    f"""DO $$ BEGIN
        IF EXISTS (SELECT 1 FROM config.event_prerequisite_action t WHERE t.event_definition_uid = {_EVENT} AND t.action_type = 'create_tenant')
           AND NOT {_HAS_CHECK} THEN
            RAISE EXCEPTION 'WFE_0011: check_start_event could not be added to E01 (an edited row holds position 1 to 3): fix config.event_prerequisite_action and run again';
        END IF; END $$""",
    "CREATE INDEX IF NOT EXISTS onboarding_case_primary_user_uid_idx ON runtime.onboarding_case (primary_user_uid)",
]

DOWNGRADE = [
    "DROP INDEX IF EXISTS runtime.onboarding_case_primary_user_uid_idx",
    f"DELETE FROM config.event_prerequisite_action WHERE event_definition_uid = {_EVENT} AND action_type = 'check_start_event'",
    _move("create_tenant", 2, 1, only_without_check=False),
    _move("create_onboarding", 3, 2, only_without_check=False),
    "ALTER TABLE runtime.onboarding_case DROP COLUMN IF EXISTS primary_user_uid",
    # no row may hold the type once the constraint is narrowed: the gate rows of any event go
    # (only E01 has one), and the creation rows parked at 13 to 17 stay where they are, disabled
    "DELETE FROM config.event_prerequisite_action WHERE action_type = 'check_start_event'",
    "ALTER TABLE config.event_prerequisite_action DROP CONSTRAINT IF EXISTS event_prerequisite_action_action_type_ck",
    f"ALTER TABLE config.event_prerequisite_action ADD CONSTRAINT event_prerequisite_action_action_type_ck CHECK (action_type IN ({_OLD}))",
]


def upgrade() -> None:
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
