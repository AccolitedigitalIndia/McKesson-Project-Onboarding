# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this data change to the real database.

Permission codes for the two Command Center actions that had none (MPL-943)

"Start onboarding" (release a case) and picking up a handoff were allowed by role and
``queue.view_own`` alone. They get a code each, so the routes can declare it and an administrator
can grant or withdraw the action without changing a role's queue:

* ``case.release`` is added and given to ``sales.account_manager``.
* ``case.pickup_handoff`` is added and given to nobody here. The matrix module gives it to
  ``mdm.specialist``, but ROLE_0001 removed every role's permissions and only the three roles of
  ROLE_0002 hold any since; the MDM Specialist gets this code with the rest of its permissions,
  when the matrix is mapped again.

The holders are the roles that take these actions on the dashboard today: a stand-in. The
matrix is still PROPOSED and the workflow design is still being agreed. In it a task's role is
set in the configurator, so when the workflow engine raises these as tasks the holder comes
from the task's role, and whoever integrates it may move, rename or drop these codes. Nothing
else reads them.

Every statement is guarded, so it is safe to run on a database that already holds some of it (for
example if another migration seeded the same code first).

Downgrade removes the mapping, then each code unless a role still holds it.

The ``CCD_`` prefix (Command Center Dashboard) keeps this revision id from clashing with another
team's migration. There is no CCD_0001: it added ``sales.account_manager`` and retired
``credit.team_lead``, which ROLE_0001 now does, so it was dropped before it was merged anywhere.

This runs after ROLE_0002, which gives ``sales.account_manager`` its other permissions.

Revision ID: CCD_0002
Revises: ROLE_0002
"""

import sqlalchemy as sa
from alembic import op

revision = "CCD_0002"
down_revision = "ROLE_0002"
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
