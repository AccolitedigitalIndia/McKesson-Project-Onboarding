# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this data change to the real database.

Permission code for the Command Center action that had none (MPL-943)

"Start onboarding" (release a case) was allowed by role and ``queue.view_own`` alone. It gets a
code, so the route can declare it and an administrator can grant or withdraw the action without
changing a role's queue: ``case.release`` is added and given to ``sales.account_manager``.

An earlier draft of this revision (never merged) also added ``case.pickup_handoff``. The workflow
design (WF v2) gives MDM work to the designated MDM person automatically, so nobody picks it up
and the code was dropped. A database that ran that draft keeps an unused code, held by nobody.

The holder is the role that takes this action on the dashboard today: a stand-in. The matrix is
still PROPOSED. In the workflow design a task's role is set in the configurator, so when the
workflow engine raises this as a task the holder comes from the task's role, and whoever
integrates it may move, rename or drop this code. Nothing else reads it.

Every statement is guarded, so it is safe to run on a database that already holds some of it (for
example if another migration seeded the same code first).

Downgrade removes the mapping, then each code unless a role still holds it.

The ``CCD_`` prefix (Command Center Dashboard) keeps this revision id from clashing with another
team's migration. There is no CCD_0001: it added ``sales.account_manager`` and retired
``credit.team_lead``, which ROLE_0001 now does, so it was dropped before it was merged anywhere.

This runs after the workflow engine's migrations (the last is WFRUNNER_0001), and so after ROLE_0003,
which takes back the permissions ROLE_0002 gave ``sales.account_manager``: ``case.release`` is the
only one the role holds until the staff mappings are signed off.

Revision ID: CCD_0002
Revises: WFRUNNER_0001
"""

import sqlalchemy as sa
from alembic import op

revision = "CCD_0002"
down_revision = "WFRUNNER_0001"
branch_labels = None
depends_on = None

# permission code -> description
_PERMISSIONS = {
    "case.release": "Release a case to onboarding (Start onboarding)",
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
