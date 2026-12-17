# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this schema change to the real database.

The owning team of a document type, and a person's "not valid" answer.

* ``config.document_type.owner_role``: the role (an ``onboard.auth_group`` key) of the team that
  decides whether a document of this type is valid. Empty: nobody decides, and the automatic check
  stands (the behaviour before this change). Stand-in until the document catalogue table exists.
* ``validation_status`` gains ``rejected`` (on the values and on the documents, one enum): a team
  member said the document is not valid, so the customer is asked to upload it again.

Downgrade turns ``rejected`` back into ``discrepancy`` and drops the column.

Revision ID: DOCT_0001
Revises: TCLK_0001
"""

from alembic import op

revision = "DOCT_0001"
down_revision = "TCLK_0001"
branch_labels = None
depends_on = None

_TABLES = (
    ("runtime.onboarding_case_document", "onboarding_case_document_validation_status_ck"),
    ("runtime.onboarding_case_value", "onboarding_case_value_validation_status_ck"),
)
_EVENT = "event_type = 'document_ai.document.checked' AND statuses IS NOT NULL"
_OLD = "('pending', 'passed', 'discrepancy', 'resolved')"
_NEW = "('pending', 'passed', 'discrepancy', 'resolved', 'rejected')"


def _check(table: str, name: str, values: str) -> None:
    op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name}")
    op.execute(f"ALTER TABLE {table} ADD CONSTRAINT {name} CHECK (validation_status IN {values})")


def upgrade() -> None:
    op.execute("ALTER TABLE config.document_type ADD COLUMN IF NOT EXISTS owner_role text")
    op.execute(
        "ALTER TABLE config.document_type DROP CONSTRAINT IF EXISTS document_type_owner_role_ck"
    )
    op.execute(
        "ALTER TABLE config.document_type ADD CONSTRAINT document_type_owner_role_ck "
        "CHECK (owner_role IS NULL OR owner_role ~ '^[a-z][a-z0-9_.]*$')"
    )
    for table, name in _TABLES:
        _check(table, name, _NEW)
    # the check event takes the new status (a no-op where the definition is not loaded yet)
    op.execute(
        "UPDATE config.event_definition SET statuses = array_append(statuses, 'rejected') "
        f"WHERE {_EVENT} AND NOT ('rejected' = ANY(statuses))"
    )


def downgrade() -> None:
    op.execute(
        "UPDATE config.event_definition SET statuses = array_remove(statuses, 'rejected') "
        f"WHERE {_EVENT}"
    )
    for table, name in _TABLES:
        op.execute(
            f"UPDATE {table} SET validation_status = 'discrepancy' WHERE validation_status = 'rejected'"
        )
        _check(table, name, _OLD)
    op.execute(
        "ALTER TABLE config.document_type DROP CONSTRAINT IF EXISTS document_type_owner_role_ck"
    )
    op.execute("ALTER TABLE config.document_type DROP COLUMN IF EXISTS owner_role")
