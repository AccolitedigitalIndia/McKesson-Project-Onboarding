"""config.rule, config.rule_version and config.config_change_log: the rows the rule editor writes.

The tables are created by migration 0010; migration 0011 relaxes ``rule_key`` and adds the
``config_change_log`` actions the rule editor needs and one-open-version index. The checks and
triggers live only in the migrations (the schema tests read them from the database).

How the rule editor uses them (services/onboard-rules):

* a rule is one ``config.rule`` row, keyed by its rule id (``rule_key``);
* every version of it is a ``config.rule_version`` row. A draft is a row in status ``draft``,
  a submitted draft is ``in_review``, an approved one is ``approved`` and a live one is
  ``published``. Approved rows are immutable (trigger ``rule_version_guard_approved``);
* the rule file (markdown) and the editor's workflow fields (file kind, effective date, submit
  reason, review comment, rejected flag) are kept in ``rule_version.expression`` (jsonb);
* every change writes one ``config_change_log`` row.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    DateTime,
    FetchedValue,
    ForeignKey,
    Index,
    Integer,
    MetaData,
    SmallInteger,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from mckesson_db.base import NAMING_CONVENTION

CONFIG = "config"


# The foreign keys to onboard."user" (created_by, updated_by, approved_by) are declared in migration
# 0010 and enforced by the database. They are not repeated here: ConfigBase has its own metadata,
# which does not contain the user table, so the ORM could not resolve them.
class ConfigBase(DeclarativeBase):
    """The config schema's own metadata. Kept apart from ``Base`` (the onboard schema) so that the
    onboard contract and ``alembic check`` stay about the onboard schema only."""

    metadata = MetaData(schema=CONFIG, naming_convention=NAMING_CONVENTION)
    __mapper_args__ = {"eager_defaults": True}


# expression_language 1: a rule file (markdown with a header). See the module docstring.
EXPRESSION_LANGUAGE_MARKDOWN = 1


class ConfigRule(ConfigBase):
    """One rule. ``rule_key`` is the rule id (lower case, hyphens or underscores)."""

    __tablename__ = "rule"

    uid: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), server_onupdate=FetchedValue()
    )
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    updated_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    retention_days: Mapped[int | None] = mapped_column(Integer)
    rule_key: Mapped[str] = mapped_column(Text, unique=True)
    name: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(Text)  # decision | condition | calculation
    owner_function: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)


class ConfigRuleVersion(ConfigBase):
    """One version of a rule: a draft, a submitted draft, an approved one or a published one."""

    __tablename__ = "rule_version"
    __table_args__ = (
        Index(
            "rule_version_one_open_idx",
            "rule_uid",
            unique=True,
            postgresql_where=text("status IN ('draft', 'in_review')"),
        ),
    )

    uid: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), server_onupdate=FetchedValue()
    )
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    updated_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    retention_days: Mapped[int | None] = mapped_column(Integer)
    rule_uid: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey(f"{CONFIG}.rule.uid")
    )
    version_no: Mapped[int] = mapped_column(Integer)
    expression: Mapped[dict[str, Any]] = mapped_column(JSONB)
    expression_language: Mapped[int] = mapped_column(
        SmallInteger, server_default=text(str(EXPRESSION_LANGUAGE_MARKDOWN))
    )
    status: Mapped[str] = mapped_column(Text, server_default=text("'draft'"))
    approved_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ConfigChangeLog(ConfigBase):
    """Append-only log of changes to config rows (no updates, see migration 0010).

    The rule editor stores ``rule_key`` in ``new_values`` on every row, so one rule's history can
    be read after the rule itself is deleted.
    """

    __tablename__ = "config_change_log"

    uid: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    retention_days: Mapped[int | None] = mapped_column(Integer)
    table_name: Mapped[str] = mapped_column(Text)
    row_uid: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    action: Mapped[str] = mapped_column(Text)
    old_values: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    new_values: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    txn_id: Mapped[int | None] = mapped_column(BigInteger)
    reason: Mapped[str | None] = mapped_column(Text)
