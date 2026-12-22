# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this data change to the real database.

Sales can see and answer their own tasks, so a Sales Account Manager can review a case and release it
from the Command Center ("Start Onboarding", Step 1).

``bd.sales_ae`` held only ``case.release`` (CCD_0002). The release is a task the workflow raises for
the role (the Sales review of Step 1): the Command Center lists it through ``queue.view_own`` and the
Workflow Runner admits the answer for a person who holds ``signoff.business_unit``. Without them the
role could open the page but not release.

The upgrade only adds: a mapping already there is left as it is. ``auth_group_permission`` has no
author or date column, so the downgrade cannot tell a mapping this migration made from one an
administrator made before it: it removes both codes from the role (``case.release`` stays).

Revision ID: SALES_0001
Revises: SOFTDEL_0001
"""

import sqlalchemy as sa
from alembic import op

revision = "SALES_0001"
down_revision = "SOFTDEL_0001"
branch_labels = None
depends_on = None

_ROLE = "bd.sales_ae"
_CODES = ["queue.view_own", "signoff.business_unit"]


def upgrade() -> None:
    bind = op.get_bind()
    for code in _CODES:
        bind.execute(
            sa.text(
                "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
                "SELECT g.uid, p.uid FROM onboard.auth_group g, onboard.auth_permission p "
                "WHERE g.group_name = :n AND p.code = :c "
                "ON CONFLICT (group_uid, permission_uid) DO NOTHING"
            ),
            {"n": _ROLE, "c": code},
        )


def downgrade() -> None:
    op.get_bind().execute(
        sa.text(
            "DELETE FROM onboard.auth_group_permission WHERE group_uid IN "
            "(SELECT uid FROM onboard.auth_group WHERE group_name = :n) "
            "AND permission_uid IN (SELECT uid FROM onboard.auth_permission WHERE code = ANY(:codes))"
        ),
        {"n": _ROLE, "codes": _CODES},
    )
