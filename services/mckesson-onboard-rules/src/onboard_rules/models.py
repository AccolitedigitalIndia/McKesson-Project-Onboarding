"""ORM models for the rule store in the `config` schema.

The tables are created by packages/python/mckesson-onboard-db (migration 0010).

The database owns the schema: triggers, CHECKs and foreign keys live in the migration. These
models only read and write the rows. Nothing here creates tables.

Where a rule editor concept is kept:

* config.rule: one row per rule. rule_key is the rule id with '-' written as '_' (the config
  CHECK allows only lowercase letters, digits and underscores). name, description and owner_function
  come from the rule file header.
* config.rule_version: one row per version. version_no is the version number. The open change
  (a draft, a submitted change or a rejected change) is the highest version_no while it is not
  approved; its status is 'draft' or 'in_review', and expression["state"] tells the rest apart.
  expression holds the markdown, the parsed header, the POC kind, the effective date, the names of
  the author and approver, and the review comments:
      {"markdown", "parsed", "poc_kind", "state", "effective_date", "author",
       "approver", "comment", "submit_reason", "review_comment"}
* config.config_change_log: the audit trail. row_uid is a uuid derived from rule_key, so the trail
  stays with the rule id even after the rule is deleted. The rule editor's own action name is kept
  in new_values["poc_action"].

Actors are onboard."user" rows (uid); the service refuses an actor it does not know (no fallback to
the system user), and a change whose author and approver are the same uid.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import JSON, Integer, String, Text, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base

CONFIG_SCHEMA = "config"
# JSONB in PostgreSQL; plain JSON where the tests run on SQLite.
JSON_TYPE = JSONB().with_variant(JSON(), "sqlite")


def _now() -> datetime:
    return datetime.now(UTC)


class Rule(Base):
    """config.rule"""

    __tablename__ = "rule"
    __table_args__ = {"schema": CONFIG_SCHEMA}

    uid: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(default=_now)
    updated_at: Mapped[datetime] = mapped_column(default=_now, onupdate=_now)
    created_by: Mapped[uuid.UUID] = mapped_column(Uuid)
    updated_by: Mapped[uuid.UUID] = mapped_column(Uuid)
    retention_days: Mapped[int | None] = mapped_column(Integer, default=None)
    rule_key: Mapped[str] = mapped_column(String(100), unique=True)
    name: Mapped[str] = mapped_column(Text)
    kind: Mapped[str] = mapped_column(String(20))
    owner_function: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text, default=None)


class RuleVersion(Base):
    """config.rule_version. Once approved a row cannot change (database trigger)."""

    __tablename__ = "rule_version"
    __table_args__ = {"schema": CONFIG_SCHEMA}

    uid: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(default=_now)
    updated_at: Mapped[datetime] = mapped_column(default=_now, onupdate=_now)
    created_by: Mapped[uuid.UUID] = mapped_column(Uuid)
    updated_by: Mapped[uuid.UUID] = mapped_column(Uuid)
    retention_days: Mapped[int | None] = mapped_column(Integer, default=None)
    rule_uid: Mapped[uuid.UUID] = mapped_column(Uuid)
    version_no: Mapped[int] = mapped_column(Integer)
    expression: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE)
    expression_language: Mapped[int] = mapped_column(Integer, default=1)
    status: Mapped[str] = mapped_column(String(20), default="draft")
    approved_by: Mapped[uuid.UUID | None] = mapped_column(Uuid, default=None)
    approved_at: Mapped[datetime | None] = mapped_column(default=None)


class ConfigChangeLog(Base):
    """config.config_change_log: the audit trail of the rule editor."""

    __tablename__ = "config_change_log"
    __table_args__ = {"schema": CONFIG_SCHEMA}

    uid: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    created_at: Mapped[datetime] = mapped_column(default=_now)
    created_by: Mapped[uuid.UUID] = mapped_column(Uuid)
    retention_days: Mapped[int | None] = mapped_column(Integer, default=None)
    table_name: Mapped[str] = mapped_column(String(100))
    row_uid: Mapped[uuid.UUID] = mapped_column(Uuid)
    action: Mapped[str] = mapped_column(String(20))
    old_values: Mapped[dict[str, Any] | None] = mapped_column(JSON_TYPE, default=None)
    new_values: Mapped[dict[str, Any] | None] = mapped_column(JSON_TYPE, default=None)
    txn_id: Mapped[int | None] = mapped_column(Integer, default=None)
    reason: Mapped[str | None] = mapped_column(Text, default=None)
