"""decision_log: the immutable record of every decision (MPL-232).

Revision ID: 0001
Revises:
Create Date: 2026-11-10

One table in the `decision_service` schema. It is append-only: a trigger rejects
UPDATE and DELETE, so a logged decision can never be changed or removed. Rules are
referenced by (rule_id, rule_version) only; there is no foreign key to onboard-rules.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

S = "decision_service"


def upgrade() -> None:
    op.create_table(
        "decision_log",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("rule_id", sa.Text(), nullable=False),
        sa.Column("rule_version", sa.Integer(), nullable=False),
        sa.Column("as_of_date", sa.Date(), nullable=False),
        sa.Column("version_effective_date", sa.Date(), nullable=False),
        sa.Column("case_id", sa.Text(), nullable=True),
        sa.Column("inputs", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("effective_inputs", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("outputs", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "matched_steps",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "flags",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("engine", sa.Text(), nullable=False),
        sa.Column("requested_by", sa.Text(), nullable=False),
        sa.Column(
            "decided_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_decision_log")),
        sa.CheckConstraint(
            "status IN ('decided', 'no_match', 'error')", name=op.f("ck_decision_log_status")
        ),
        sa.CheckConstraint("rule_version >= 1", name=op.f("ck_decision_log_rule_version_positive")),
        schema=S,
    )
    op.create_index(
        op.f("ix_decision_log_rule_id_decided_at"),
        "decision_log",
        ["rule_id", "decided_at"],
        schema=S,
    )
    op.create_index(op.f("ix_decision_log_case_id"), "decision_log", ["case_id"], schema=S)

    # Append-only: a logged decision can never be changed or removed.
    op.execute(
        f"""
        CREATE FUNCTION {S}.forbid_change() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION '% is append-only: % is not allowed', TG_TABLE_NAME, TG_OP;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        f"""
        CREATE TRIGGER trg_decision_log_append_only
        BEFORE UPDATE OR DELETE ON {S}.decision_log
        FOR EACH ROW EXECUTE FUNCTION {S}.forbid_change()
        """
    )


def downgrade() -> None:
    # Dropping the table drops its trigger; the function goes after it.
    op.drop_table("decision_log", schema=S)
    op.execute(f"DROP FUNCTION {S}.forbid_change()")
