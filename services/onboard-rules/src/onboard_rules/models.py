"""Tables: rules, rule_versions, rule_drafts, rule_audit_log."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import JSON, Date, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base

STATUSES = ("draft", "submitted", "approved", "rejected")


def _now() -> datetime:
    return datetime.now(UTC)


class Rule(Base):
    """The rule as it stands. `content` is the latest text: the live text when approved,
    the draft text while draft / submitted / rejected."""

    __tablename__ = "rules"

    id: Mapped[str] = mapped_column(String(100), primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text, default="")
    content: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), index=True, default="draft")
    kind: Mapped[str] = mapped_column(String(30), default="decision rule")
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now,
                                                 onupdate=_now)

    versions: Mapped[list[RuleVersion]] = relationship(
        back_populates="rule", order_by="RuleVersion.version_num", cascade="all, delete-orphan")
    draft: Mapped[RuleDraft | None] = relationship(
        back_populates="rule", uselist=False, cascade="all, delete-orphan")

    @property
    def current_version(self) -> int | None:
        return self.versions[-1].version_num if self.versions else None


class RuleVersion(Base):
    """An approved version. Rows are only ever inserted, never updated or deleted."""

    __tablename__ = "rule_versions"
    __table_args__ = (UniqueConstraint("rule_id", "version_num"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    rule_id: Mapped[str] = mapped_column(ForeignKey("rules.id"), index=True)
    version_num: Mapped[int] = mapped_column(Integer)
    effective_date: Mapped[date] = mapped_column(Date)
    content: Mapped[str] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(String(100))  # the author
    approved_by: Mapped[str] = mapped_column(String(100))
    comment: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    rule: Mapped[Rule] = relationship(back_populates="versions")


class RuleDraft(Base):
    """The one open draft of a rule (a new rule, or a new revision of an approved one)."""

    __tablename__ = "rule_drafts"

    draft_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    rule_id: Mapped[str] = mapped_column(ForeignKey("rules.id"), unique=True, index=True)
    content: Mapped[str] = mapped_column(Text)
    created_by: Mapped[str] = mapped_column(String(100))
    submit_reason: Mapped[str] = mapped_column(Text, default="")
    review_comment: Mapped[str] = mapped_column(Text, default="")  # latest rejection reason
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now,
                                                 onupdate=_now)

    rule: Mapped[Rule] = relationship(back_populates="draft")


class RuleAuditLog(Base):
    """Who did what and when. No foreign key, so the trail survives a deleted draft rule."""

    __tablename__ = "rule_audit_log"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    rule_id: Mapped[str] = mapped_column(String(100), index=True)
    action: Mapped[str] = mapped_column(String(40))
    actor: Mapped[str] = mapped_column(String(100))
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
