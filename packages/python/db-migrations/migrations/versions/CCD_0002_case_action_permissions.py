# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this data change to the real database.

Permission codes for the two Command Center actions that had none (MPL-943)

"Start onboarding" (release a case) and picking up a handoff were allowed by role and
``queue.view_own`` alone. They get a code each, so the routes can declare it and an administrator
can grant or withdraw the action without changing a role's queue:

* ``case.release`` is added and given to ``sales.account_manager``.
* ``case.pickup_handoff`` is added and given to ``mdm.specialist``.

The holders are the roles that take these actions on the dashboard. The launch confirmation
belongs to Sales / Account Manager (``sales.account_manager``): where the workflow design names
Sales Ops for that task, its queue maps to this role. The matrix is still PROPOSED. When the
workflow engine raises these as tasks, the role comes from the task's queue, and whoever
integrates it may rename these codes to match the engine's. Nothing else reads them.

Every statement is guarded, so it is safe to run on a database that already holds some of it (for
example if another migration seeded the same code first).

Downgrade removes the two mappings, then each code unless a role still holds it.

The ``CCD_`` prefix (Command Center Dashboard) keeps this revision id from clashing with another
team's migration.

Revision ID: CCD_0002
Revises: CCD_0001
"""

import sqlalchemy as sa
from alembic import op

revision = "CCD_0002"
down_revision = "CCD_0001"
branch_labels = None
depends_on = None

# permission code -> description
_PERMISSIONS = {
    "case.release": "Release a case to onboarding (Start onboarding)",
    "case.pickup_handoff": "Pick up a handoff",
}

# role -> the codes this migration gives it
_GRANTS = {
    "sales.account_manager": ["case.release"],
    "mdm.specialist": ["case.pickup_handoff"],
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
    for name, codes in _GRANTS.items():
        for code in codes:
            bind.execute(
                sa.text(
                    "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
                    "SELECT g.uid, p.uid FROM onboard.auth_group g, onboard.auth_permission p "
                    "WHERE g.group_name = :n AND p.code = :c "
                    "ON CONFLICT (group_uid, permission_uid) DO NOTHING"
                ),
                {"n": name, "c": code},
            )


def downgrade() -> None:
    bind = op.get_bind()
    for name, codes in _GRANTS.items():
        for code in codes:
            bind.execute(
                sa.text(
                    "DELETE FROM onboard.auth_group_permission WHERE group_uid IN "
                    "(SELECT uid FROM onboard.auth_group WHERE group_name = :n) AND permission_uid IN "
                    "(SELECT uid FROM onboard.auth_permission WHERE code = :c)"
                ),
                {"n": name, "c": code},
            )
    for code in _PERMISSIONS:
        # A code an administrator gave to another role stays, so that mapping is not broken.
        bind.execute(
            sa.text(
                "DELETE FROM onboard.auth_permission WHERE code = :c AND NOT EXISTS "
                "(SELECT 1 FROM onboard.auth_group_permission gp WHERE gp.permission_uid = auth_permission.uid)"
            ),
            {"c": code},
        )
