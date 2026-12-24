# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this data change to the real database.

The owning team of a document type, and a person's "not valid" answer.

* ``config.document_type.owner_role``: the role (an ``onboard.auth_group`` key) of the team that
  decides whether a document of this type is valid. Empty: nobody decides, and the automatic check
  stands (the behaviour before this change). Stand-in until the document catalogue table exists.
* ``validation_status`` gains ``rejected`` (on the values and on the documents, one enum): a team
  member said the document is not valid, so the customer is asked to upload it again.

Downgrade removes ``rejected`` from the check event again.

Since the baseline (BASE_0001) the schema part of this revision is in the baseline; only its
data part is kept here, so the order of the data changes stays what it was.

Revision ID: DOCT_0001
Revises: PWLOGIN_0003
"""


from alembic import op

revision = "DOCT_0001"
down_revision = "PWLOGIN_0003"
branch_labels = None
depends_on = None

_EVENT = "event_type = 'document_ai.document.checked' AND statuses IS NOT NULL"


def upgrade() -> None:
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
