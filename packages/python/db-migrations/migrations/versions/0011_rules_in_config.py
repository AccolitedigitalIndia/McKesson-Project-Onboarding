# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema change to the real database.

The rule editor (services/onboard-rules) writes its rules into config.rule and config.rule_version
instead of its own schema. This migration makes the existing config tables fit that use:

* ``rule_key`` may contain hyphens. The rule files name rules like ``monitored-path``, and the
  rule id is also the public id in the API, so it is not converted.
* ``config_change_log.action`` gains ``submit``, ``reject`` and ``seed`` (the editor's actions).
  The others (insert, update, delete, approve, publish) are unchanged.
* At most one open version per rule: a version in ``draft`` or ``in_review``. A rule that is
  being revised has its one open version, and a second one is refused by the database.

No table is added and no column is changed. The editor's own fields (the rule file's markdown,
its kind, the effective date, the submit reason and the review comment) go in
``config.rule_version.expression`` (jsonb), as the models module describes.

Revision ID: 0011
Revises: 0010
"""

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

_UPGRADE = [
    r"""
ALTER TABLE config.rule DROP CONSTRAINT rule_rule_key_ck
""",
    r"""
ALTER TABLE config.rule ADD CONSTRAINT rule_rule_key_ck CHECK (rule_key ~ '^[a-z0-9][a-z0-9_-]*$')
""",
    r"""
ALTER TABLE config.config_change_log DROP CONSTRAINT config_change_log_action_ck
""",
    r"""
ALTER TABLE config.config_change_log ADD CONSTRAINT config_change_log_action_ck CHECK (action IN ('insert', 'update', 'delete', 'approve', 'publish', 'submit', 'reject', 'seed'))
""",
    r"""
CREATE UNIQUE INDEX rule_version_one_open_idx ON config.rule_version (rule_uid) WHERE status IN ('draft', 'in_review')
""",
]

_DOWNGRADE = [
    # Fails, on purpose, when the data no longer fits the older rules (for example a hyphenated
    # rule_key or a submit action). Remove those rows first.
    r"""
DROP INDEX config.rule_version_one_open_idx
""",
    r"""
ALTER TABLE config.config_change_log DROP CONSTRAINT config_change_log_action_ck
""",
    r"""
ALTER TABLE config.config_change_log ADD CONSTRAINT config_change_log_action_ck CHECK (action IN ('insert', 'update', 'delete', 'approve', 'publish'))
""",
    r"""
ALTER TABLE config.rule DROP CONSTRAINT rule_rule_key_ck
""",
    r"""
ALTER TABLE config.rule ADD CONSTRAINT rule_rule_key_ck CHECK (rule_key ~ '^[a-z0-9_]+$')
""",
]


def upgrade() -> None:
    for statement in _UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in _DOWNGRADE:
        op.execute(statement)
