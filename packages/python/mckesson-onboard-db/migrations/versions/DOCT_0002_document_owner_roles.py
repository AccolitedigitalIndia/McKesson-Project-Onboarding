# ruff: noqa: E501
"""Database migration (Alembic), not a test: sets data in the real database.

The stand-in owning teams of the document types of flow v2.1 Step 4 (a placeholder until the document
catalogue exists, open item Q3). A release only inserts reference rows, so the types that an earlier
release already created would keep no owner: this sets it, only where nobody set one and only on rows
nobody edited since the seed (``updated_by`` is the system user).

Runs before ``WFR_0002``, whose published snapshot carries the owners. Safe to run again.
The downgrade clears the owners this revision set.

Revision ID: DOCT_0002
Revises: DOCT_0001
"""

from alembic import op

revision = "DOCT_0002"
down_revision = "DOCT_0001"
branch_labels = None
depends_on = None

_SYSTEM_USER = "ffffffff-ffff-ffff-ffff-ffffffffffff"
_OWNERS = {
    "w_9": "credit.specialist",
    "credit_application": "credit.specialist",
    "state_license_copy": "mdm.specialist",
    "dea_registration_copy": "gpo.specialist",
    "attestation_letter": "technology.specialist",
}


def upgrade() -> None:
    for type_key, role in _OWNERS.items():
        op.execute(
            f"UPDATE config.document_type SET owner_role = '{role}' "
            f"WHERE type_key = '{type_key}' AND owner_role IS NULL AND updated_by = '{_SYSTEM_USER}'"
        )


def downgrade() -> None:
    for type_key, role in _OWNERS.items():
        op.execute(
            f"UPDATE config.document_type SET owner_role = NULL "
            f"WHERE type_key = '{type_key}' AND owner_role = '{role}' AND updated_by = '{_SYSTEM_USER}'"
        )
