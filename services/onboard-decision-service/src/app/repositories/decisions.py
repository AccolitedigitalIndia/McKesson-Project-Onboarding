"""Data access for `decision_log`. Append and read only; the table is immutable by trigger."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import DecisionLog


async def append(
    session: AsyncSession,
    *,
    rule_id: str,
    rule_version: int,
    as_of_date: date,
    version_effective_date: date,
    case_id: str | None,
    inputs: dict[str, Any],
    effective_inputs: dict[str, Any],
    status: str,
    outputs: dict[str, Any],
    matched_steps: list[int],
    flags: list[str],
    detail: str | None,
    engine: str,
    requested_by: str,
) -> DecisionLog:
    """Insert one decision. Flushes (gets the id and timestamp); the caller commits."""
    row = DecisionLog(
        rule_id=rule_id,
        rule_version=rule_version,
        as_of_date=as_of_date,
        version_effective_date=version_effective_date,
        case_id=case_id,
        inputs=inputs,
        effective_inputs=effective_inputs,
        status=status,
        outputs=outputs,
        matched_steps=matched_steps,
        flags=flags,
        detail=detail,
        engine=engine,
        requested_by=requested_by,
    )
    session.add(row)
    await session.flush()
    return row


async def get(session: AsyncSession, decision_id: uuid.UUID) -> DecisionLog | None:
    return await session.get(DecisionLog, decision_id)


async def list_decisions(
    session: AsyncSession,
    *,
    rule_id: str | None,
    case_id: str | None,
    limit: int,
    offset: int,
) -> list[DecisionLog]:
    stmt = select(DecisionLog).order_by(DecisionLog.decided_at.desc(), DecisionLog.id)
    if rule_id is not None:
        stmt = stmt.where(DecisionLog.rule_id == rule_id)
    if case_id is not None:
        stmt = stmt.where(DecisionLog.case_id == case_id)
    return list((await session.scalars(stmt.limit(limit).offset(offset))).all())
