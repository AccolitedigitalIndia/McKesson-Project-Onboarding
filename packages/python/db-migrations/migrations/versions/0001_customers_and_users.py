# ruff: noqa: E501
"""customers, contacts, addresses, verifications, customer_users

All tables use a UUID primary key (gen_random_uuid(), built in since
PostgreSQL 13). Readable identifiers live in unique `customer_code` /
`verification_code` columns.

Revision ID: 0001
Revises:
"""

from typing import Any

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def _id() -> sa.Column[Any]:
    return sa.Column(
        "id",
        postgresql.UUID(as_uuid=True),
        primary_key=True,
        server_default=sa.text("gen_random_uuid()"),
    )


def _customer_fk() -> sa.Column[Any]:
    return sa.Column(
        "customer_id",
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey("customers.id", ondelete="CASCADE"),
        nullable=False,
    )


def upgrade() -> None:
    op.create_table(
        "customers",
        _id(),
        sa.Column("customer_code", sa.Text, nullable=False, unique=True),
        sa.Column("archetype", sa.Text, nullable=False),
        sa.Column("legal_name", sa.Text, nullable=False),
        sa.Column("dba", sa.Text),
        sa.Column("specialty", sa.Text),
        sa.Column("tax_id", sa.Text, nullable=False),
        sa.Column("npi", sa.Text),
        sa.Column("dea", sa.Text),
        sa.Column("gln", sa.Text),
        sa.Column("hin", sa.Text),
        sa.Column("state_license_number", sa.Text),
        sa.Column("state_license_expiry", sa.Text),
        sa.Column("website", sa.Text),
        sa.Column("estimated_annual_purchase_usd", sa.Numeric(16, 2)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )

    op.create_table(
        "customer_addresses",
        _id(),
        _customer_fk(),
        sa.Column("kind", sa.Text, nullable=False),
        sa.Column("position", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("line_1", sa.Text, nullable=False),
        sa.Column("line_2", sa.Text),
        sa.Column("city", sa.Text, nullable=False),
        sa.Column("state", sa.Text, nullable=False),
        sa.Column("zip", sa.Text, nullable=False),
        sa.CheckConstraint("kind IN ('legal', 'ship_to')", name="ck_customer_addresses_kind"),
    )
    op.create_index("ix_customer_addresses_customer_id", "customer_addresses", ["customer_id"])

    op.create_table(
        "customer_contacts",
        _id(),
        _customer_fk(),
        sa.Column("position", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("role", sa.Text, nullable=False),
        sa.Column("first_name", sa.Text, nullable=False),
        sa.Column("last_name", sa.Text, nullable=False),
        sa.Column("title", sa.Text),
        sa.Column("phone", sa.Text),
        sa.Column("email", sa.Text),
    )
    op.create_index("ix_customer_contacts_customer_id", "customer_contacts", ["customer_id"])

    op.create_table(
        "regulatory_verifications",
        _id(),
        sa.Column("verification_code", sa.Text, nullable=False, unique=True),
        _customer_fk(),
        sa.Column("position", sa.Integer, nullable=False, server_default=sa.text("0")),
        sa.Column("type", sa.Text, nullable=False),
        sa.Column("identifier", sa.Text),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("source", sa.Text),
        sa.Column(
            "issues", postgresql.JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")
        ),
        sa.Column("checked_at", sa.DateTime(timezone=True)),
        sa.Column("details", sa.Text),
        sa.UniqueConstraint("customer_id", "type", name="uq_verifications_customer_type"),
    )

    op.create_table(
        "customer_users",
        _id(),
        _customer_fk(),
        sa.Column("okta_sub", sa.Text, unique=True),
        sa.Column("invited_email", sa.Text, nullable=False),
        sa.Column("role", sa.Text, nullable=False, server_default=sa.text("'member'")),
        sa.Column("status", sa.Text, nullable=False, server_default=sa.text("'invited'")),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("bound_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("role IN ('owner', 'member')", name="ck_customer_users_role"),
        sa.CheckConstraint(
            "status IN ('invited', 'active', 'disabled')", name="ck_customer_users_status"
        ),
    )
    op.create_index("ix_customer_users_customer_id", "customer_users", ["customer_id"])
    op.create_index(
        "ix_customer_users_invited_email", "customer_users", [sa.text("lower(invited_email)")]
    )
    op.create_index(
        "uq_customer_users_customer_email",
        "customer_users",
        ["customer_id", sa.text("lower(invited_email)")],
        unique=True,
    )


def downgrade() -> None:
    op.drop_table("customer_users")
    op.drop_table("regulatory_verifications")
    op.drop_table("customer_contacts")
    op.drop_table("customer_addresses")
    op.drop_table("customers")
