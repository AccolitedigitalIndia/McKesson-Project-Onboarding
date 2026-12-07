# ruff: noqa: E501
"""customer_insights

AI insight cards per customer, moved from insights.json into the database so
they can change without restarting the API.

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "customer_insights",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("insight_code", sa.Text, nullable=False, unique=True),
        sa.Column(
            "customer_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("customers.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("position", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("type", sa.Text, nullable=False),
        sa.Column(
            "summary_bullets",
            postgresql.JSONB,
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column("field", sa.Text),
        sa.Column("confidence", sa.Numeric(4, 3), nullable=False),
        sa.Column("source", sa.Text, nullable=False),
        sa.CheckConstraint(
            "type IN ('suggestion', 'warning', 'info')", name="ck_customer_insights_type"
        ),
        sa.CheckConstraint(
            "confidence >= 0 AND confidence <= 1", name="ck_customer_insights_confidence"
        ),
    )
    op.create_index("ix_customer_insights_customer_id", "customer_insights", ["customer_id"])


def downgrade() -> None:
    op.drop_table("customer_insights")
