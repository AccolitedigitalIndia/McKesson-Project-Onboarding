# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema change to the real database.

Handoff readiness: the milestones each function (Credit, GPO enrollment, MDM account setup) needs.

``config.milestone`` lists them for a workflow version, in order, each with the fact that says it
has been reached. Nothing about a case's progress is stored: the worker reads the facts of the case
and says which milestones are done, and which one is next. A fact is of the same workflow version
(the foreign key), and a published version cannot change its milestones (the same guard as its
facts and steps).

Revision ID: WFE_0005
Revises: WFE_0004
"""

from alembic import op

revision = "WFE_0005"
down_revision = "WFE_0004"
branch_labels = None
depends_on = None

_UPGRADE = [
    r"""
CREATE TABLE config.milestone (
  uid                            uuid NOT NULL DEFAULT gen_random_uuid(),
  created_at                     timestamptz NOT NULL DEFAULT now(),
  updated_at                     timestamptz NOT NULL DEFAULT now(),
  created_by                     uuid NOT NULL,
  updated_by                     uuid NOT NULL,
  retention_days                 integer,
  workflow_version_uid           uuid NOT NULL,
  function_key                   text NOT NULL,
  function_label                 text NOT NULL,
  function_position              smallint NOT NULL,
  position                       smallint NOT NULL,
  milestone_key                  text NOT NULL,
  label                          text NOT NULL,
  fact_key                       text NOT NULL,
  CONSTRAINT milestone_pk PRIMARY KEY (uid),
  CONSTRAINT milestone_created_by_fk FOREIGN KEY (created_by) REFERENCES onboard."user" (uid),
  CONSTRAINT milestone_updated_by_fk FOREIGN KEY (updated_by) REFERENCES onboard."user" (uid),
  CONSTRAINT milestone_workflow_version_uid_fk FOREIGN KEY (workflow_version_uid) REFERENCES config.workflow_version (uid),
  CONSTRAINT milestone_fact_fk FOREIGN KEY (workflow_version_uid, fact_key) REFERENCES config.fact_definition (workflow_version_uid, fact_key),
  CONSTRAINT milestone_function_position_uk UNIQUE (workflow_version_uid, function_key, position),
  CONSTRAINT milestone_function_key_uk UNIQUE (workflow_version_uid, function_key, milestone_key),
  CONSTRAINT milestone_function_key_ck CHECK (function_key ~ '^[a-z0-9_]+$'),
  CONSTRAINT milestone_milestone_key_ck CHECK (milestone_key ~ '^[a-z0-9_]+$'),
  CONSTRAINT milestone_position_ck CHECK (position >= 1 AND function_position >= 1),
  CONSTRAINT milestone_retention_days_ck CHECK (retention_days IS NULL OR retention_days > 0)
)
""",
    "CREATE INDEX milestone_version ON config.milestone (workflow_version_uid, function_position, position)",
    "CREATE TRIGGER milestone_set_updated_at BEFORE UPDATE ON config.milestone FOR EACH ROW EXECUTE FUNCTION onboard.set_updated_at()",
    "CREATE TRIGGER milestone_guard_version BEFORE INSERT OR UPDATE OR DELETE ON config.milestone FOR EACH ROW EXECUTE FUNCTION config.guard_version_content('version', 'draft')",
]

_DOWNGRADE = ["DROP TABLE config.milestone"]


def upgrade() -> None:
    for statement in _UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in _DOWNGRADE:
        op.execute(statement)
