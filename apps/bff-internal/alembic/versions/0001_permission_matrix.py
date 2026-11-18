# ruff: noqa: E501
"""staff_users, groups, actions, group_actions, user_actions

Revision ID: 0001
Revises:
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def _id() -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        "id",
        postgresql.UUID(as_uuid=True),
        primary_key=True,
        server_default=sa.text("gen_random_uuid()"),
    )


def _ts(name: str) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())


def upgrade() -> None:
    op.create_table(
        "staff_users",
        _id(),
        sa.Column("idp_user_id", sa.Text, nullable=False, unique=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("email", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False, server_default=sa.text("'active'")),
        sa.Column("last_sign_in_at", sa.DateTime(timezone=True)),
        sa.Column("last_refresh_at", sa.DateTime(timezone=True)),
        sa.Column("deactivated_at", sa.DateTime(timezone=True)),
        _ts("created_at"),
        _ts("updated_at"),
        sa.CheckConstraint("status IN ('active', 'inactive')", name="ck_staff_users_status"),
    )
    op.create_index("uq_staff_users_email", "staff_users", [sa.text("lower(email)")], unique=True)

    op.create_table(
        "groups", _id(), sa.Column("name", sa.Text, nullable=False, unique=True), _ts("created_at")
    )
    op.create_table(
        "actions", _id(), sa.Column("name", sa.Text, nullable=False, unique=True), _ts("created_at")
    )

    op.create_table(
        "group_actions",
        sa.Column(
            "group_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("groups.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "action_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("actions.id", ondelete="CASCADE"),
            primary_key=True,
        ),
    )
    op.create_table(
        "user_actions",
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("staff_users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "action_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("actions.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        _ts("granted_at"),
    )


def downgrade() -> None:
    op.drop_table("user_actions")
    op.drop_table("group_actions")
    op.drop_table("actions")
    op.drop_table("groups")
    op.drop_table("staff_users")
