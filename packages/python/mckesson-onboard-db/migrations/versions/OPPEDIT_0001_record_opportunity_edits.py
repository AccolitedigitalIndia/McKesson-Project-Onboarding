"""Database migration (Alembic), not a test: applies this data change to the real database.

An opportunity edited in Salesforce is recorded on the case (MPL-1067 AC2)

The event ``salesforce.opportunity.edited`` (E02) was defined but had no prerequisite action, so an
edit was stored in the inbox and nothing else happened. This adds the action ``record_values``
(source ``sales``, the opportunity's fields only) at position 1: the event's values become the next
version of the case's values (a value equal to the current one changes nothing), so the case
keeps the old and the new value.

An existing administrator (role ``portal.admin``) approves the row, as a workflow release is
approved; none is created. With no administrator yet, or without the event definition, the revision
logs why and records itself without adding the row. Alembic does not run it again: add the row by
hand with the statement of ``upgrade`` (it is guarded by ``ON CONFLICT DO NOTHING``), or include it
in the next workflow release. Look for ``opportunity_edit_action_skipped`` in the migrate Job's log.

The downgrade removes exactly this row.

Revision ID: OPPEDIT_0001
Revises: CLOCK_0001
"""

import logging

import sqlalchemy as sa
from alembic import op

revision = "OPPEDIT_0001"
down_revision = "CLOCK_0001"
branch_labels = None
depends_on = None

log = logging.getLogger("alembic.runtime.migration")

_SYSTEM = "ffffffff-ffff-ffff-ffff-ffffffffffff"
_EVENT = "salesforce.opportunity.edited"
# The opportunity's own fields only: an edit never writes a lookup result, a failed flag, a SAP
# number or the contact email (that one belongs to the contact's user).
_PARAMS = (
    '{"source": "sales", "fields": ["specialty", "est_drug_spend", "services", '
    '"location_count", "existing_customer", "legal_name", "address"]}'
)


def upgrade() -> None:
    bind = op.get_bind()
    event = bind.execute(
        sa.text("SELECT uid FROM config.event_definition WHERE event_type = :e"), {"e": _EVENT}
    ).scalar_one_or_none()
    if event is None:
        log.error("opportunity_edit_action_skipped reason=no_event_definition event=%s", _EVENT)
        return
    approver = bind.execute(
        sa.text(
            'SELECT u.uid FROM onboard."user" u JOIN onboard.user_group ug ON ug.user_uid = u.uid '
            "JOIN onboard.auth_group g ON g.uid = ug.group_uid "
            "WHERE g.group_name = 'portal.admin' AND u.user_type = 'internal' "
            "AND u.status = 'active' ORDER BY u.created_at, u.uid LIMIT 1"
        )
    ).scalar_one_or_none()
    if approver is None:
        log.error("opportunity_edit_action_skipped reason=no_approver event=%s", _EVENT)
        return
    added = bind.execute(
        sa.text(
            "INSERT INTO config.event_prerequisite_action (created_by, updated_by, "
            "event_definition_uid, position, action_type, params, enabled, status, approved_by, "
            "approved_at) "
            "VALUES (:sys, :sys, :d, 1, 'record_values', CAST(:p AS jsonb), true, 'approved', "
            ":by, now()) ON CONFLICT (event_definition_uid, position) DO NOTHING"
        ),
        {"sys": _SYSTEM, "d": event, "p": _PARAMS, "by": approver},
    )
    if added.rowcount:
        return
    # position 1 is taken: ours from an earlier run (nothing to do), or another action (the edit
    # would never be recorded, so say so: do not let the revision pass in silence)
    taken = bind.execute(
        sa.text(
            "SELECT action_type FROM config.event_prerequisite_action "
            "WHERE event_definition_uid = :d AND position = 1"
        ),
        {"d": event},
    ).scalar_one_or_none()
    if taken == "record_values":
        log.info("opportunity_edit_action_present event=%s", _EVENT)
    else:
        log.error(
            "opportunity_edit_action_skipped reason=position_taken event=%s action_type=%s",
            _EVENT,
            taken,
        )


def downgrade() -> None:
    op.execute(
        "DELETE FROM config.event_prerequisite_action p USING config.event_definition d "
        f"WHERE p.event_definition_uid = d.uid AND d.event_type = '{_EVENT}' AND p.position = 1 "
        "AND p.action_type = 'record_values'"
    )
