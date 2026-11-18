"""staff_users: deactivation consistency check + status index (I28 v2)

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Make any pre-existing rows satisfy the new check before adding it.
    op.execute(
        "UPDATE staff_users SET deactivated_at = COALESCE(deactivated_at, now()) "
        "WHERE status = 'inactive'"
    )
    op.execute("UPDATE staff_users SET deactivated_at = NULL WHERE status = 'active'")
    op.create_check_constraint(
        "ck_staff_users_deactivated",
        "staff_users",
        sa.text("(status = 'inactive') = (deactivated_at IS NOT NULL)"),
    )
    op.create_index("ix_staff_users_status", "staff_users", ["status"])


def downgrade() -> None:
    op.drop_index("ix_staff_users_status", table_name="staff_users")
    op.drop_constraint("ck_staff_users_deactivated", "staff_users", type_="check")
