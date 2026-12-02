"""ORM models for the `rules_editor` schema.

These mirror alembic/versions/0001_rules_tables.py, which is the source of truth for the
PostgreSQL layout (columns, constraints, triggers). On PostgreSQL the schema is selected
with a search_path (see db.py), so the names below are unqualified.

Status model (the migration's CHECK constraints allow these values only):
  rules.status           draft | submitted | approved   (superseded = withdrawn draft)
  rule_drafts.status     draft | submitted
  approvals.status       pending | approved | rejected
A rejected change is a draft whose approval was rejected: the rule stays `draft` and the
rejection lives in approvals/approval_decisions. The API reports it as `rejected`.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base

JsonType = JSON().with_variant(JSONB(), "postgresql")

DRAFT = "draft"
SUBMITTED = "submitted"
APPROVED = "approved"
SUPERSEDED = "superseded"  # a draft that was withdrawn before any approval

PENDING = "pending"
APPROVED_DECISION = "approved"
REJECTED = "rejected"

PARSER_VERSION = "rule-format-1"


def new_id() -> uuid.UUID:
    return uuid.uuid4()


def _now() -> datetime:
    return datetime.now(UTC)


class Rule(Base):
    """A rule's stable identity. `rule_code` is the human id used in URLs (e.g. `R-001`).
    `content` is the live text: the approved text, or the draft text while a change is open."""

    __tablename__ = "rules"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    rule_code: Mapped[str] = mapped_column(Text, unique=True)
    name: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text, default="")
    content: Mapped[str] = mapped_column(Text, default="")
    status: Mapped[str] = mapped_column(Text, default=DRAFT)
    kind: Mapped[str] = mapped_column(Text, default="decision rule")
    owner: Mapped[str | None] = mapped_column(Text)
    is_copy: Mapped[bool] = mapped_column(Boolean, default=False)
    source: Mapped[str | None] = mapped_column(Text)
    source_version: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    versions: Mapped[list[RuleVersion]] = relationship(
        back_populates="rule", order_by="RuleVersion.version_num"
    )
    draft: Mapped[RuleDraft | None] = relationship(
        back_populates="rule", uselist=False, cascade="all, delete-orphan"
    )

    @property
    def current_version(self) -> int | None:
        return self.versions[-1].version_num if self.versions else None


class RuleVersion(Base):
    """An approved version. Rows are only ever inserted (the database forbids UPDATE/DELETE)."""

    __tablename__ = "rule_versions"
    __table_args__ = (
        UniqueConstraint("rule_id", "version_num", name="uq_rule_versions_rule_version"),
        UniqueConstraint("rule_id", "effective_date", name="uq_rule_versions_rule_effective"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    rule_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("rules.id", ondelete="RESTRICT"))
    version_num: Mapped[int] = mapped_column(Integer)
    effective_date: Mapped[date] = mapped_column(Date)
    content: Mapped[str] = mapped_column(Text)
    content_json: Mapped[dict[str, Any]] = mapped_column(JsonType)
    parser_version: Mapped[str] = mapped_column(Text, default=PARSER_VERSION)
    created_by: Mapped[str] = mapped_column(Text)  # the author
    approval_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("approvals.id", ondelete="RESTRICT"), index=True
    )  # None for seeded sample versions
    reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    rule: Mapped[Rule] = relationship(back_populates="versions")
    approval: Mapped[Approval | None] = relationship()


class RuleDraft(Base):
    """The one open draft of a rule: a new rule, or a new revision of an approved one.
    The service keeps at most one draft per rule."""

    __tablename__ = "rule_drafts"
    __table_args__ = (Index("ix_rule_drafts_created_by_status", "created_by", "status"),)

    draft_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    rule_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("rules.id", ondelete="CASCADE"), index=True
    )
    content: Mapped[str] = mapped_column(Text)
    content_json: Mapped[dict[str, Any] | None] = mapped_column(JsonType)
    base_version: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(Text, default=DRAFT)
    checks_json: Mapped[dict[str, Any] | None] = mapped_column(JsonType)
    approval_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("approvals.id", ondelete="SET NULL"), index=True
    )
    created_by: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    rule: Mapped[Rule] = relationship(back_populates="draft")
    approval: Mapped[Approval | None] = relationship()


class Approval(Base):
    """One row per submission. Groups the draft(s) it covers."""

    __tablename__ = "approvals"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    submitted_by: Mapped[str] = mapped_column(Text)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    status: Mapped[str] = mapped_column(Text, default=PENDING)
    summary: Mapped[str | None] = mapped_column(Text)

    decision: Mapped[ApprovalDecision | None] = relationship(
        back_populates="approval", uselist=False, cascade="all, delete-orphan"
    )


class ApprovalDecision(Base):
    """The reviewer's decision on an approval (one per approval)."""

    __tablename__ = "approval_decisions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    approval_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("approvals.id", ondelete="CASCADE"), unique=True
    )
    decided_by: Mapped[str] = mapped_column(Text)
    decision: Mapped[str] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(Text)
    effective_date: Mapped[date | None] = mapped_column(Date)
    checks_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JsonType)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    approval: Mapped[Approval] = relationship(back_populates="decision")


class RuleAuditLog(Base):
    """Who did what and when. Append-only (the database forbids UPDATE/DELETE)."""

    __tablename__ = "rule_audit_log"
    __table_args__ = (Index("ix_rule_audit_log_rule_ts", "rule_id", "timestamp"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=new_id)
    rule_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("rules.id", ondelete="RESTRICT"), index=True
    )
    approval_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("approvals.id", ondelete="RESTRICT"), index=True
    )
    action: Mapped[str] = mapped_column(Text)
    actor: Mapped[str] = mapped_column(Text, index=True)
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    details: Mapped[dict[str, Any]] = mapped_column(JsonType, default=dict)
