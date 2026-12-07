"""create items table

Sample resource for the service blueprint. Replace this migration with your
service's own initial schema when you copy the blueprint.

Constraint names follow app.db.base.NAMING_CONVENTION. They are wrapped in
op.f() ("already final") because Alembic applies the target metadata's naming
convention to migration ops too; a bare "ck_items_status" would become
"ck_items_ck_items_status".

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


def upgrade() -> None:
    op.create_table(
        "items",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), server_default=sa.text("'active'"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_items")),
        sa.UniqueConstraint("name", name=op.f("uq_items_name")),
        sa.CheckConstraint("status IN ('active', 'archived')", name=op.f("ck_items_status")),
    )
    op.create_index(op.f("ix_items_status"), "items", ["status"])


def downgrade() -> None:
    op.drop_index(op.f("ix_items_status"), table_name="items")
    op.drop_table("items")
