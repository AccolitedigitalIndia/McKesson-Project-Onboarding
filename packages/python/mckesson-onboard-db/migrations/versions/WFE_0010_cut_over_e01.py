# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this data change to the real database.

The cut-over of the start event (MPL-1061, PROGRESS.md "left to do" 1): the start event
``salesforce.opportunity.secure_voc`` no longer creates the onboarding's records itself. Its
prerequisite actions ``record_values``, ``add_external_ref``, ``create_user``, ``record_identifier``
and ``create_account`` are DISABLED and moved to positions 13 to 17 (not deleted, so setting
``enabled`` back restores the old behaviour with no deployment). Step S01's ``onboard.*``
operations, which already exist, are then the ones that create those records. Intake keeps
``create_tenant`` and ``create_onboarding`` (positions 1 and 2).

Only rows nobody has edited since they were seeded are touched (``updated_by`` is the system user).
The step can be repeated, and finds the rows by their type, not by their position: a release that
is loaded later (``WFR_0001`` again, by the release-retry Job) inserts the old rows at positions 3
to 7 again, and this removes those copies. A database that has not loaded the release has no such
rows, and nothing happens.

Downgrade puts the rows back at positions 3 to 7, enabled. It cannot restore a row a person edited
in between.

Revision ID: WFE_0010
Revises: WFE_0009
"""

from alembic import op

revision = "WFE_0010"
down_revision = "WFE_0009"
branch_labels = None
depends_on = None

SYSTEM = "ffffffff-ffff-ffff-ffff-ffffffffffff"
START_EVENT = "salesforce.opportunity.secure_voc"
# the five creations of the start event: where they were, where they go
MOVED = [
    ("record_values", 3, 13),
    ("add_external_ref", 4, 14),
    ("create_user", 5, 15),
    ("record_identifier", 6, 16),
    ("create_account", 7, 17),
]
_MAP = ", ".join(f"('{kind}', {old}, {new})" for kind, old, new in MOVED)
_EVENT = f"(SELECT uid FROM config.event_definition WHERE event_type = '{START_EVENT}')"

UPGRADE = [
    # a copy a later release loaded at the old position, when the row is already at its new one
    f"""DELETE FROM config.event_prerequisite_action a USING (VALUES {_MAP}) AS t(kind, old, new)
        WHERE a.event_definition_uid = {_EVENT} AND a.action_type = t.kind AND a.position <> t.new
        AND a.updated_by = '{SYSTEM}'
        AND EXISTS (SELECT 1 FROM config.event_prerequisite_action b
                    WHERE b.event_definition_uid = a.event_definition_uid AND b.position = t.new
                    AND b.action_type = t.kind)""",
    f"""UPDATE config.event_prerequisite_action a SET position = t.new, enabled = false
        FROM (VALUES {_MAP}) AS t(kind, old, new)
        WHERE a.event_definition_uid = {_EVENT} AND a.action_type = t.kind
        AND (a.position <> t.new OR a.enabled) AND a.updated_by = '{SYSTEM}'""",
]

DOWNGRADE = [
    f"""UPDATE config.event_prerequisite_action a SET position = t.old, enabled = true
        FROM (VALUES {_MAP}) AS t(kind, old, new)
        WHERE a.event_definition_uid = {_EVENT} AND a.action_type = t.kind
        AND a.position = t.new AND a.updated_by = '{SYSTEM}'""",
]


def upgrade() -> None:
    for stmt in UPGRADE:
        op.execute(stmt)


def downgrade() -> None:
    for stmt in DOWNGRADE:
        op.execute(stmt)
