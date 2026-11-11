"""The evaluate flow: check facts, pick the version in effect, run it, log the decision.

Order matters:
1. Facts must exist in the catalog; otherwise the request is rejected and nothing is logged
   (it is not a decision, it is an invalid request).
2. The version in effect on `as_of_date` is chosen from the approved versions
   (onboard-rules). Unknown rule or no version in effect: rejected, not logged.
3. From here on a rule version is involved, so the outcome is always logged, including
   when it cannot be read or evaluated (status `error`): "which rule decided what" must
   be answerable for failures too.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, date, datetime
from typing import Any, Protocol

from rule_schema import Rule, RuleParseError, parse_rule
from sqlalchemy.ext.asyncio import AsyncSession

from app.clients.rules import RuleVersion, select_version
from app.db.models import DecisionLog
from app.engine import EvaluationError, EvaluationResult, Evaluator
from app.errors import RuleUnreadable
from app.repositories import decisions
from app.schemas.decision import DecisionOut, EvaluateRequest


def to_out(row: DecisionLog) -> DecisionOut:
    return DecisionOut(
        decision_id=row.id,
        rule_id=row.rule_id,
        rule_version=row.rule_version,
        version_effective_date=row.version_effective_date,
        as_of_date=row.as_of_date,
        status=row.status,  # constrained by the CHECK constraint
        outputs=row.outputs,
        matched_steps=row.matched_steps,
        flags=row.flags,
        detail=row.detail,
        engine=row.engine,
        decided_at=row.decided_at,
    )


class RulesSource(Protocol):
    async def approved_versions(self, rule_id: str) -> list[RuleVersion]: ...


class CatalogSource(Protocol):
    async def require_known(self, names: Iterable[str]) -> None: ...


class DecisionService:
    def __init__(self, rules: RulesSource, catalog: CatalogSource, evaluator: Evaluator) -> None:
        self._rules = rules
        self._catalog = catalog
        self._evaluator = evaluator

    async def evaluate(
        self, session: AsyncSession, req: EvaluateRequest, requested_by: str
    ) -> DecisionOut:
        await self._catalog.require_known(req.facts)
        as_of = req.as_of_date or datetime.now(UTC).date()
        versions = await self._rules.approved_versions(req.rule_id)
        version = select_version(req.rule_id, versions, as_of)

        result: EvaluationResult | None = None
        failure: str | None = None
        try:
            rule = self._parse(version)
            result = self._evaluator.evaluate(rule, req.facts)
        except (RuleParseError, EvaluationError) as exc:
            failure = _plain(exc, version)

        row = await self._log(
            session, req, version, as_of, requested_by, result=result, failure=failure
        )
        await session.commit()
        if failure is not None:
            raise RuleUnreadable(
                failure,
                decision_id=str(row.id),
                rule_id=version.rule_id,
                rule_version=version.version_num,
            )
        return to_out(row)

    @staticmethod
    def _parse(version: RuleVersion) -> Rule:
        return parse_rule(version.content)

    async def _log(
        self,
        session: AsyncSession,
        req: EvaluateRequest,
        version: RuleVersion,
        as_of: date,
        requested_by: str,
        *,
        result: EvaluationResult | None,
        failure: str | None,
    ) -> DecisionLog:
        if failure is not None or result is None:
            status = "error"
            outputs: dict[str, Any] = {}
            detail: str | None = failure
        elif result.decided:
            status, outputs, detail = "decided", result.outputs, None
        else:
            status, outputs = "no_match", {}
            detail = "No step of the rule applied to these facts."
        return await decisions.append(
            session,
            rule_id=version.rule_id,
            rule_version=version.version_num,
            as_of_date=as_of,
            version_effective_date=version.effective_date,
            case_id=req.case_id,
            inputs=req.facts,
            effective_inputs=result.effective_facts if result else req.facts,
            status=status,
            outputs=outputs,
            matched_steps=result.matched_steps if result else [],
            flags=result.flags if result else [],
            detail=detail,
            engine=self._evaluator.name,
            requested_by=requested_by,
        )


def _plain(exc: Exception, version: RuleVersion) -> str:
    where = f"Rule '{version.rule_id}' version {version.version_num}"
    if isinstance(exc, RuleParseError):
        return f"{where} cannot be read: {exc}"
    return f"{where} cannot be evaluated: {exc}"
