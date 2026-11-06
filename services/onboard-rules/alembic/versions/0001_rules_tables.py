# ruff: noqa: E501
"""rules, rule_versions, rule_drafts, rule_audit_log, approvals, approval_decisions

Six tables in the `rules_editor` schema (MPL-219 design, MPL-234).

Constraint names follow app.db.base.NAMING_CONVENTION. They are wrapped in
op.f() ("already final") because Alembic applies the target metadata's naming
convention to migration ops too; a bare "ck_rules_status" would become
"ck_rules_ck_rules_status".

Rules about the data, enforced in the database:
  * rule_versions and rule_audit_log are append-only (UPDATE/DELETE raise).
  * A version is unique per (rule_id, version_num) and per (rule_id, effective_date).
  * A rejected decision needs a reason; an approved one needs an effective date.
  * The reviewer cannot be the person who submitted the approval.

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

S = "rules_editor"


def _id(name: str = "id") -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        name,
        postgresql.UUID(as_uuid=True),
        server_default=sa.text("gen_random_uuid()"),
        nullable=False,
    )


def _ts(name: str) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(
        name, sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
    )


def _uuid(name: str, *, nullable: bool) -> sa.Column:  # type: ignore[type-arg]
    return sa.Column(name, postgresql.UUID(as_uuid=True), nullable=nullable)


def upgrade() -> None:
    # --- rules -------------------------------------------------------------
    op.create_table(
        "rules",
        _id(),
        sa.Column("rule_code", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("content", sa.Text(), server_default=sa.text("''"), nullable=False),
        sa.Column("status", sa.Text(), server_default=sa.text("'draft'"), nullable=False),
        sa.Column("kind", sa.Text(), server_default=sa.text("'decision rule'"), nullable=False),
        sa.Column("owner", sa.Text(), nullable=True),
        sa.Column("is_copy", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("source", sa.Text(), nullable=True),
        sa.Column("source_version", sa.Text(), nullable=True),
        _ts("created_at"),
        _ts("updated_at"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rules")),
        sa.UniqueConstraint("rule_code", name=op.f("uq_rules_rule_code")),
        sa.CheckConstraint(
            "status IN ('draft', 'validated', 'submitted', 'approved', 'effective', 'superseded')",
            name=op.f("ck_rules_status"),
        ),
        sa.CheckConstraint(
            "is_copy = false OR source IS NOT NULL", name=op.f("ck_rules_copy_has_source")
        ),
        schema=S,
    )
    op.create_index("ix_rules_status", "rules", ["status"], schema=S)

    # --- approvals: one per submission; groups the drafts it covers ---------
    op.create_table(
        "approvals",
        _id(),
        sa.Column("submitted_by", sa.Text(), nullable=False),
        _ts("submitted_at"),
        sa.Column("status", sa.Text(), server_default=sa.text("'pending'"), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_approvals")),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected')", name=op.f("ck_approvals_status")
        ),
        schema=S,
    )
    op.create_index(
        "ix_approvals_pending",
        "approvals",
        ["submitted_at"],
        schema=S,
        postgresql_where=sa.text("status = 'pending'"),
    )
    op.create_index("ix_approvals_submitted_by", "approvals", ["submitted_by"], schema=S)

    # --- rule_versions: immutable approved versions -------------------------
    op.create_table(
        "rule_versions",
        _id(),
        _uuid("rule_id", nullable=False),
        sa.Column("version_num", sa.Integer(), nullable=False),
        sa.Column("effective_date", sa.Date(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("content_json", postgresql.JSONB(), nullable=False),
        sa.Column("parser_version", sa.Text(), nullable=False),
        sa.Column("created_by", sa.Text(), nullable=False),
        _uuid("approval_id", nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        _ts("created_at"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rule_versions")),
        sa.ForeignKeyConstraint(
            ["rule_id"],
            [f"{S}.rules.id"],
            name=op.f("fk_rule_versions_rule_id_rules"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["approval_id"],
            [f"{S}.approvals.id"],
            name=op.f("fk_rule_versions_approval_id_approvals"),
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("rule_id", "version_num", name=op.f("uq_rule_versions_rule_version")),
        sa.UniqueConstraint(
            "rule_id", "effective_date", name=op.f("uq_rule_versions_rule_effective")
        ),
        sa.CheckConstraint("version_num >= 1", name=op.f("ck_rule_versions_version_num")),
        schema=S,
    )
    op.create_index("ix_rule_versions_approval_id", "rule_versions", ["approval_id"], schema=S)

    # --- rule_drafts: working copies; approval_id groups them ---------------
    op.create_table(
        "rule_drafts",
        _id("draft_id"),
        _uuid("rule_id", nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("content_json", postgresql.JSONB(), nullable=True),
        sa.Column("base_version", sa.Integer(), nullable=True),
        sa.Column("status", sa.Text(), server_default=sa.text("'draft'"), nullable=False),
        sa.Column("checks_json", postgresql.JSONB(), nullable=True),
        _uuid("approval_id", nullable=True),
        sa.Column("created_by", sa.Text(), nullable=False),
        _ts("created_at"),
        _ts("updated_at"),
        sa.PrimaryKeyConstraint("draft_id", name=op.f("pk_rule_drafts")),
        sa.ForeignKeyConstraint(
            ["rule_id"],
            [f"{S}.rules.id"],
            name=op.f("fk_rule_drafts_rule_id_rules"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["approval_id"],
            [f"{S}.approvals.id"],
            name=op.f("fk_rule_drafts_approval_id_approvals"),
            ondelete="SET NULL",
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'validated', 'submitted')", name=op.f("ck_rule_drafts_status")
        ),
        sa.CheckConstraint(
            "status <> 'submitted' OR approval_id IS NOT NULL",
            name=op.f("ck_rule_drafts_submitted_has_approval"),
        ),
        sa.CheckConstraint(
            "base_version IS NULL OR base_version >= 1", name=op.f("ck_rule_drafts_base_version")
        ),
        schema=S,
    )
    op.create_index("ix_rule_drafts_rule_id", "rule_drafts", ["rule_id"], schema=S)
    op.create_index("ix_rule_drafts_approval_id", "rule_drafts", ["approval_id"], schema=S)
    op.create_index(
        "ix_rule_drafts_created_by_status", "rule_drafts", ["created_by", "status"], schema=S
    )
    # A rule appears at most once in one approval.
    op.create_index(
        "uq_rule_drafts_approval_rule",
        "rule_drafts",
        ["approval_id", "rule_id"],
        unique=True,
        schema=S,
        postgresql_where=sa.text("approval_id IS NOT NULL"),
    )

    # --- approval_decisions: one reviewer decision per approval -------------
    op.create_table(
        "approval_decisions",
        _id(),
        _uuid("approval_id", nullable=False),
        sa.Column("decided_by", sa.Text(), nullable=False),
        sa.Column("decision", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("effective_date", sa.Date(), nullable=True),
        sa.Column("checks_snapshot", postgresql.JSONB(), nullable=True),
        _ts("decided_at"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_approval_decisions")),
        sa.ForeignKeyConstraint(
            ["approval_id"],
            [f"{S}.approvals.id"],
            name=op.f("fk_approval_decisions_approval_id_approvals"),
            ondelete="CASCADE",
        ),
        sa.UniqueConstraint("approval_id", name=op.f("uq_approval_decisions_approval")),
        sa.CheckConstraint(
            "decision IN ('approved', 'rejected')", name=op.f("ck_approval_decisions_decision")
        ),
        sa.CheckConstraint(
            "decision <> 'rejected' OR (reason IS NOT NULL AND length(btrim(reason)) > 0)",
            name=op.f("ck_approval_decisions_reject_needs_reason"),
        ),
        sa.CheckConstraint(
            "decision <> 'approved' OR effective_date IS NOT NULL",
            name=op.f("ck_approval_decisions_approve_needs_date"),
        ),
        schema=S,
    )
    op.create_index(
        "ix_approval_decisions_decided_by", "approval_decisions", ["decided_by"], schema=S
    )

    # --- rule_audit_log: append-only ----------------------------------------
    op.create_table(
        "rule_audit_log",
        _id(),
        _uuid("rule_id", nullable=True),
        _uuid("approval_id", nullable=True),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        _ts("timestamp"),
        sa.Column(
            "details", postgresql.JSONB(), server_default=sa.text("'{}'::jsonb"), nullable=False
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_rule_audit_log")),
        sa.ForeignKeyConstraint(
            ["rule_id"],
            [f"{S}.rules.id"],
            name=op.f("fk_rule_audit_log_rule_id_rules"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["approval_id"],
            [f"{S}.approvals.id"],
            name=op.f("fk_rule_audit_log_approval_id_approvals"),
            ondelete="RESTRICT",
        ),
        schema=S,
    )
    op.create_index(
        "ix_rule_audit_log_rule_ts", "rule_audit_log", ["rule_id", "timestamp"], schema=S
    )
    op.create_index("ix_rule_audit_log_approval_id", "rule_audit_log", ["approval_id"], schema=S)
    op.create_index("ix_rule_audit_log_actor", "rule_audit_log", ["actor"], schema=S)

    # --- guards ---------------------------------------------------------------
    op.execute(
        f"""
        CREATE FUNCTION {S}.forbid_change() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION '% is append-only: % is not allowed', TG_TABLE_NAME, TG_OP
                USING ERRCODE = 'restrict_violation';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    for table in ("rule_versions", "rule_audit_log"):
        op.execute(
            f"""
            CREATE TRIGGER trg_{table}_append_only
            BEFORE UPDATE OR DELETE ON {S}.{table}
            FOR EACH ROW EXECUTE FUNCTION {S}.forbid_change()
            """
        )

    op.execute(
        f"""
        CREATE FUNCTION {S}.check_reviewer_not_author() RETURNS trigger AS $$
        BEGIN
            IF EXISTS (
                SELECT 1 FROM {S}.approvals a
                WHERE a.id = NEW.approval_id AND a.submitted_by = NEW.decided_by
            ) THEN
                RAISE EXCEPTION 'reviewer % cannot decide an approval they submitted', NEW.decided_by
                    USING ERRCODE = 'check_violation';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        f"""
        CREATE TRIGGER trg_approval_decisions_reviewer_not_author
        BEFORE INSERT ON {S}.approval_decisions
        FOR EACH ROW EXECUTE FUNCTION {S}.check_reviewer_not_author()
        """
    )


def downgrade() -> None:
    # Dropping a table drops its triggers and indexes; the functions are dropped explicitly.
    op.drop_table("rule_audit_log", schema=S)
    op.drop_table("approval_decisions", schema=S)
    op.drop_table("rule_drafts", schema=S)
    op.drop_table("rule_versions", schema=S)
    op.drop_table("approvals", schema=S)
    op.drop_table("rules", schema=S)
    op.execute(f"DROP FUNCTION {S}.check_reviewer_not_author()")
    op.execute(f"DROP FUNCTION {S}.forbid_change()")
