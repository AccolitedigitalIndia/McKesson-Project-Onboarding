# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this data change to the real database.

The permission that says "sees every case and task of the tenants you belong to"

Until now the workflow runner's visibility module (``app.visibility``) gave that view to two role
names written in code (``FULL_VIEW_ROLES``: ``onboarding.team_lead`` and ``portal.admin``). It reads
a permission instead, ``case.view_all_in_tenant``, so an administrator can give the view to a role
on the Permissions page without a release. The tenant scope (ADR-0008) still comes first.

The code is new on purpose. ``case.view_cross_team`` and ``queue.view_team`` are held by Sales,
Technology, Customer Success and every department team lead (ROLE_0002, TASK_0001), and none of
those sees every case.

* Creates the code.
* Maps it to ``onboarding.team_lead`` and ``portal.admin``, but only where the role already holds
  some permission. ROLE_0001 left some roles holding nothing in some environments (production),
  and a role that holds nothing gets no session: this migration must not give one a session. So
  whoever could sign in as either role before keeps the view they had, and no role gains a
  sign-in.

Every statement is guarded, so it is safe to run twice. Downgrade removes the two mappings and the
code (the code only if no other role holds it: a mapping an administrator made stays).

Revision ID: VIS_0001
Revises: SALES_0001
"""

import sqlalchemy as sa
from alembic import op

revision = "VIS_0001"
down_revision = "SALES_0001"
branch_labels = None
depends_on = None

# Frozen copies of VISIBILITY_ACTIONS and VISIBILITY_ROLES in the models package's
# permission_matrix (a unit test compares them).
_CODE = "case.view_all_in_tenant"
_DESCRIPTION = "View every case and task of the tenants you belong to"
_ROLES = ("onboarding.team_lead", "portal.admin")


def upgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "INSERT INTO onboard.auth_permission (code, description) VALUES (:c, :d) "
            "ON CONFLICT (code) DO NOTHING"
        ),
        {"c": _CODE, "d": _DESCRIPTION},
    )
    bind.execute(
        sa.text(
            "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
            "SELECT g.uid, p.uid FROM onboard.auth_group g, onboard.auth_permission p "
            "WHERE g.group_name = ANY(:roles) AND p.code = :c "
            "AND EXISTS (SELECT 1 FROM onboard.auth_group_permission held WHERE held.group_uid = g.uid) "
            "ON CONFLICT (group_uid, permission_uid) DO NOTHING"
        ),
        {"roles": list(_ROLES), "c": _CODE},
    )


def downgrade() -> None:
    bind = op.get_bind()
    bind.execute(
        sa.text(
            "DELETE FROM onboard.auth_group_permission WHERE group_uid IN "
            "(SELECT uid FROM onboard.auth_group WHERE group_name = ANY(:roles)) "
            "AND permission_uid IN (SELECT uid FROM onboard.auth_permission WHERE code = :c)"
        ),
        {"roles": list(_ROLES), "c": _CODE},
    )
    bind.execute(
        sa.text(
            "DELETE FROM onboard.auth_permission WHERE code = :c AND NOT EXISTS "
            "(SELECT 1 FROM onboard.auth_group_permission gp WHERE gp.permission_uid = auth_permission.uid)"
        ),
        {"c": _CODE},
    )
