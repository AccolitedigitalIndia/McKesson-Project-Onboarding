"""ORM models against a real PostgreSQL database built by the real migrations."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any

import pytest
from alembic.config import Config
from app.db.enums import ApprovalStatus, Decision, DraftStatus, RuleStatus
from app.db.models import (
    AppendOnlyError,
    Approval,
    ApprovalDecision,
    Rule,
    RuleAuditLog,
    RuleDraft,
    RuleVersion,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload


def test_insert_and_navigate_relationships(
    migrated_database: Config, session_runner: Callable[..., Any]
) -> None:
    async def create(session: AsyncSession) -> None:
        rule = Rule(rule_code="monitored-path", name="Monitored path", owner="Sales Ops")
        approval = Approval(submitted_by="sarah", summary="Lower threshold")
        session.add_all([rule, approval])
        await session.flush()

        # Server defaults come back without a lazy load (eager_defaults).
        assert rule.id is not None and rule.status == RuleStatus.DRAFT
        assert rule.kind == "decision rule" and rule.is_copy is False
        assert rule.created_at is not None
        assert approval.status == ApprovalStatus.PENDING

        session.add_all(
            [
                RuleDraft(
                    rule_id=rule.id,
                    content="# draft",
                    status=DraftStatus.SUBMITTED,
                    approval_id=approval.id,
                    created_by="sarah",
                    base_version=1,
                ),
                RuleVersion(
                    rule_id=rule.id,
                    version_num=1,
                    effective_date=date(2026, 12, 1),
                    content="# v1",
                    content_json={"id": "monitored-path"},
                    parser_version="seed-0",
                    created_by="seed",
                ),
                RuleAuditLog(
                    rule_id=rule.id,
                    approval_id=approval.id,
                    action="submitted",
                    actor="sarah",
                    details={"restatement": "lower the threshold"},
                ),
                ApprovalDecision(
                    approval_id=approval.id,
                    decided_by="rita",
                    decision=Decision.APPROVED,
                    effective_date=date(2026, 12, 15),
                ),
            ]
        )

    async def read(session: AsyncSession) -> None:
        rule = (
            await session.execute(
                select(Rule)
                .where(Rule.rule_code == "monitored-path")
                .options(
                    selectinload(Rule.versions),
                    selectinload(Rule.drafts).selectinload(RuleDraft.approval),
                    selectinload(Rule.audit_events),
                )
            )
        ).scalar_one()
        assert [v.version_num for v in rule.versions] == [1]
        assert [d.status for d in rule.drafts] == [DraftStatus.SUBMITTED]
        assert rule.drafts[0].approval is not None
        assert rule.audit_events[0].details == {"restatement": "lower the threshold"}

        approval = (
            await session.execute(
                select(Approval).options(
                    selectinload(Approval.decision),
                    selectinload(Approval.drafts),
                    selectinload(Approval.audit_events),
                )
            )
        ).scalar_one()
        assert approval.decision is not None and approval.decision.decided_by == "rita"
        assert len(approval.drafts) == 1 and len(approval.audit_events) == 1

    session_runner(create)
    session_runner(read)


def test_orm_refuses_to_change_or_delete_append_only_rows(
    migrated_database: Config, session_runner: Callable[..., Any]
) -> None:
    async def create(session: AsyncSession) -> None:
        rule = Rule(rule_code="r1", name="r1")
        session.add(rule)
        await session.flush()
        session.add_all(
            [
                RuleVersion(
                    rule_id=rule.id,
                    version_num=1,
                    effective_date=date(2026, 12, 1),
                    content="md",
                    content_json={},
                    parser_version="seed-0",
                    created_by="seed",
                ),
                RuleAuditLog(rule_id=rule.id, action="seeded", actor="seed"),
            ]
        )

    async def change_version(session: AsyncSession) -> None:
        version = (await session.execute(select(RuleVersion))).scalar_one()
        version.content = "changed"
        await session.flush()

    async def delete_audit(session: AsyncSession) -> None:
        event = (await session.execute(select(RuleAuditLog))).scalar_one()
        await session.delete(event)
        await session.flush()

    session_runner(create)
    with pytest.raises(AppendOnlyError):
        session_runner(change_version)
    with pytest.raises(AppendOnlyError):
        session_runner(delete_audit)


def test_updated_at_moves_on_update(
    migrated_database: Config, session_runner: Callable[..., Any]
) -> None:
    async def create(session: AsyncSession) -> None:
        session.add(Rule(rule_code="r1", name="r1"))

    async def rename(session: AsyncSession) -> None:
        rule = (await session.execute(select(Rule))).scalar_one()
        before = rule.updated_at
        rule.name = "renamed"
        await session.flush()
        assert rule.updated_at >= before  # refreshed through RETURNING, no lazy load

    session_runner(create)
    session_runner(rename)
