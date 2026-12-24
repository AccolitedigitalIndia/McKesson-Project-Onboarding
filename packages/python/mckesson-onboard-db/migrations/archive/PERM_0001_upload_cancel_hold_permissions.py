# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this data change to the real database.

Three permission codes for actions that had none (proposed, pending product confirmation)

* ``document.upload``: upload a document to a case. The upload route checks only the tenant scope
  today, so anyone who can see the case can upload.
* ``case.cancel``: cancel a case (the "Cancel the case" event of the Workflow Test Console).
* ``case.hold``: place a document or a case on hold. The customer API maps the ``place_hold``
  action to ``document.review`` today, together with ``request_info``; this code lets the two be
  granted apart.

The codes are only created. No role holds them, so every action that already works keeps working
and nothing is granted by this revision (a route still declares the code it checks today until
the pairing is signed off); an administrator maps them to roles on the Permissions page. They are
not in the permission matrix module of the models package yet, which is the matrix of the product document's grid.

Every statement is guarded, so it is safe to run on a database that already holds a code.

Downgrade removes each code unless a role holds it (a mapping an administrator made stays, so it
is not broken).

Revision ID: PERM_0001
Revises: WFR_0005
"""

import sqlalchemy as sa
from alembic import op

revision = "PERM_0001"
down_revision = "WFR_0005"
branch_labels = None
depends_on = None

# permission code -> description
_PERMISSIONS = {
    "document.upload": "Upload a document to a case",
    "case.cancel": "Cancel a case",
    "case.hold": "Place a document or a case on hold",
}


def upgrade() -> None:
    bind = op.get_bind()
    for code, description in _PERMISSIONS.items():
        bind.execute(
            sa.text(
                "INSERT INTO onboard.auth_permission (code, description) VALUES (:c, :d) "
                "ON CONFLICT (code) DO NOTHING"
            ),
            {"c": code, "d": description},
        )


def downgrade() -> None:
    bind = op.get_bind()
    for code in _PERMISSIONS:
        bind.execute(
            sa.text(
                "DELETE FROM onboard.auth_permission WHERE code = :c AND NOT EXISTS "
                "(SELECT 1 FROM onboard.auth_group_permission gp WHERE gp.permission_uid = auth_permission.uid)"
            ),
            {"c": code},
        )
