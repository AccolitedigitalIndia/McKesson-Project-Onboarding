"""ORM models. Every model must be imported here so Alembic sees it.

`decision_log` is the immutable record of every decision: which rule and version
ran, with what inputs, which step matched, and what came out. It is append-only,
enforced by a trigger in the migration. The rule is identified by `rule_id` +
`rule_version` only (plain columns, no foreign key into onboard-rules' schema).
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from sqlalchemy import CheckConstraint, Index, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

OUTCOMES = ("decided", "no_match", "error")


class DecisionLog(Base):
    __tablename__ = "decision_log"
    __table_args__ = (
        CheckConstraint(
            "status IN ({})".format(", ".join(f"'{s}'" for s in OUTCOMES)),
            name="status",
        ),
        CheckConstraint("rule_version >= 1", name="rule_version_positive"),
        Index(None, "rule_id", "decided_at"),
        Index(None, "case_id"),
    )
    # Fetch server-generated values (id, decided_at) via RETURNING on INSERT; async
    # sessions cannot lazy-load them afterwards.
    __mapper_args__ = {"eager_defaults": True}

    id: Mapped[uuid.UUID] = mapped_column(
        primary_key=True, server_default=text("gen_random_uuid()")
    )
    rule_id: Mapped[str]
    rule_version: Mapped[int]
    # The "as of" date used to pick the version, and the version's own effective date.
    as_of_date: Mapped[date]
    version_effective_date: Mapped[date]
    case_id: Mapped[str | None]
    # Facts exactly as received, and the facts after assumptions were applied.
    inputs: Mapped[dict[str, Any]]
    effective_inputs: Mapped[dict[str, Any]]
    status: Mapped[str]
    outputs: Mapped[dict[str, Any]]
    # Which numbered steps matched (e.g. [1, 3]); the "matched row" of the decision.
    matched_steps: Mapped[list[int]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    flags: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    # Human-readable reason when status is `no_match` or `error`.
    detail: Mapped[str | None]
    engine: Mapped[str]
    requested_by: Mapped[str]
    decided_at: Mapped[datetime] = mapped_column(server_default=text("now()"))
