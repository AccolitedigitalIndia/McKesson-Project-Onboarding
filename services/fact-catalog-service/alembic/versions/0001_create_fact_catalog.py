"""create facts and fact_relationships

The fact catalog: the facts (inputs) and outcomes (outputs) that rules can
reference, plus links between them. The entry shape follows what the rule
editor already uses (services/onboard-rules FORMAT.md "Data catalog").

Constraint names follow app.db.base.NAMING_CONVENTION. They are wrapped in
op.f() ("already final") because Alembic applies the target metadata's naming
convention to migration ops too; a bare "ck_facts_kind" would become
"ck_facts_ck_facts_kind".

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
        "facts",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column(
            "aliases", postgresql.JSONB(), server_default=sa.text("'[]'::jsonb"), nullable=False
        ),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column("category", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("example", sa.Text(), nullable=True),
        sa.Column("allowed_values", postgresql.JSONB(), nullable=True),
        sa.Column(
            "collected_at_intake", sa.Boolean(), server_default=sa.text("true"), nullable=False
        ),
        sa.Column(
            "downstream_systems",
            postgresql.JSONB(),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("source", sa.Text(), server_default=sa.text("'seed'"), nullable=False),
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
        sa.PrimaryKeyConstraint("id", name=op.f("pk_facts")),
        sa.UniqueConstraint("name", name=op.f("uq_facts_name")),
        sa.CheckConstraint("kind IN ('fact', 'outcome', 'both')", name=op.f("ck_facts_kind")),
        sa.CheckConstraint(
            "type IN ('yes/no', 'number', 'money', 'text', 'date', 'choice', 'choices', 'state')",
            name=op.f("ck_facts_type"),
        ),
        sa.CheckConstraint("source IN ('seed', 'admin')", name=op.f("ck_facts_source")),
        sa.CheckConstraint("name ~ '^[a-z][a-z0-9_]*$'", name=op.f("ck_facts_name_format")),
        sa.CheckConstraint("length(btrim(label)) > 0", name=op.f("ck_facts_label_not_blank")),
        sa.CheckConstraint(
            "jsonb_typeof(aliases) = 'array'", name=op.f("ck_facts_aliases_is_array")
        ),
        sa.CheckConstraint(
            "jsonb_typeof(downstream_systems) = 'array'",
            name=op.f("ck_facts_downstream_is_array"),
        ),
        sa.CheckConstraint(
            "allowed_values IS NULL OR jsonb_typeof(allowed_values) = 'array'",
            name=op.f("ck_facts_allowed_values_is_array"),
        ),
        sa.CheckConstraint(
            "type NOT IN ('choice', 'choices') OR "
            "(allowed_values IS NOT NULL AND jsonb_array_length(allowed_values) > 0)",
            name=op.f("ck_facts_choice_has_allowed_values"),
        ),
    )
    # Labels match example-table columns to facts, so they must be unambiguous
    # across facts AND outcomes, ignoring case.
    op.create_index("uq_facts_label_lower", "facts", [sa.text("lower(label)")], unique=True)
    op.create_index(op.f("ix_facts_category"), "facts", ["category"])
    op.create_index(op.f("ix_facts_kind"), "facts", ["kind"])

    op.create_table(
        "fact_relationships",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            server_default=sa.text("gen_random_uuid()"),
            nullable=False,
        ),
        sa.Column("fact_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("related_fact_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("relationship_type", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_fact_relationships")),
        sa.ForeignKeyConstraint(
            ["fact_id"],
            ["facts.id"],
            name=op.f("fk_fact_relationships_fact_id_facts"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["related_fact_id"],
            ["facts.id"],
            name=op.f("fk_fact_relationships_related_fact_id_facts"),
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint(
            "fact_id",
            "related_fact_id",
            "relationship_type",
            name=op.f("uq_fact_relationships_link"),
        ),
        sa.CheckConstraint(
            "relationship_type IN ('derived_from', 'related_to')",
            name=op.f("ck_fact_relationships_relationship_type"),
        ),
        sa.CheckConstraint(
            "fact_id <> related_fact_id", name=op.f("ck_fact_relationships_not_self")
        ),
    )
    op.create_index(
        op.f("ix_fact_relationships_related_fact_id"), "fact_relationships", ["related_fact_id"]
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_fact_relationships_related_fact_id"), table_name="fact_relationships")
    op.drop_table("fact_relationships")
    op.drop_index(op.f("ix_facts_kind"), table_name="facts")
    op.drop_index(op.f("ix_facts_category"), table_name="facts")
    op.drop_index("uq_facts_label_lower", table_name="facts")
    op.drop_table("facts")
