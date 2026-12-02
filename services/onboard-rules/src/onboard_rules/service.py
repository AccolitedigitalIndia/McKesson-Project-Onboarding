"""Business logic: CRUD, drafts, versions, approval workflow, validation and audit trail.

Every change writes an audit row in the same transaction. Approved versions are immutable:
rows in rule_versions are only inserted. Rules are addressed by their human id
(`rule_code`, e.g. R-001); the database key is a UUID.
"""

from __future__ import annotations

import json
from dataclasses import asdict, replace
from datetime import UTC, date, datetime
from functools import lru_cache
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from . import models as m
from .domain.catalog import Catalog, load_catalog
from .domain.checks import CATEGORIES, CheckContext, parse_text, run, split
from .domain.format import ParseError, parse_rule, write_rule
from .domain.format import Rule as ParsedRule
from .errors import Conflict, Forbidden, NotFound, ValidationFailed
from .schemas import (
    AuditOut,
    DeleteResult,
    IssueOut,
    Page,
    RuleListItem,
    RuleOut,
    RuleSaved,
    ValidationResult,
    VersionOut,
)


@lru_cache
def get_catalog() -> Catalog:
    return load_catalog()


def _rejected_clause() -> Any:
    """SQL: the rule's open draft belongs to a rejected approval."""
    return (
        select(m.Approval.id)
        .join(m.RuleDraft, m.RuleDraft.approval_id == m.Approval.id)
        .where(m.RuleDraft.rule_id == m.Rule.id, m.Approval.status == m.REJECTED)
        .exists()
    )


def parsed_to_json(parsed: ParsedRule) -> dict[str, Any]:
    """The parsed rule as plain JSON (for rule_versions.content_json)."""
    return json.loads(json.dumps(asdict(parsed), default=str))


class RuleService:
    def __init__(self, session: Session, catalog: Catalog | None = None):
        self.s = session
        self.catalog = catalog or get_catalog()

    # ---------- helpers ----------

    def _get(self, rule_code: str) -> m.Rule:
        rule = self.s.scalar(select(m.Rule).where(m.Rule.rule_code == rule_code))
        if rule is None:
            raise NotFound(f"Rule '{rule_code}' does not exist")
        return rule

    def _audit(
        self,
        rule: m.Rule | None,
        action: str,
        actor: str,
        approval_id: Any = None,
        **details: Any,
    ) -> None:
        self.s.add(
            m.RuleAuditLog(
                rule_id=rule.id if rule is not None else None,
                approval_id=approval_id,
                action=action,
                actor=actor,
                details=details,
            )
        )

    @staticmethod
    def _status(r: m.Rule) -> str:
        """The status the API reports. A draft whose approval was rejected reads `rejected`."""
        d = r.draft
        if r.status == m.DRAFT and d is not None and d.approval is not None:
            if d.approval.status == m.REJECTED:
                return "rejected"
        return r.status

    def _created_by(self, rule: m.Rule) -> str:
        actor = self.s.scalar(
            select(m.RuleAuditLog.actor)
            .where(
                m.RuleAuditLog.rule_id == rule.id,
                m.RuleAuditLog.action.in_(("created", "seeded")),
            )
            .order_by(m.RuleAuditLog.timestamp)
            .limit(1)
        )
        return actor or ""

    def _out(self, r: m.Rule) -> RuleOut:
        d = r.draft
        decision = d.approval.decision if d and d.approval else None
        review = decision.reason or "" if decision and decision.decision == m.REJECTED else ""
        return RuleOut(
            id=r.rule_code,
            name=r.name,
            description=r.description or "",
            kind=r.kind,
            status=self._status(r),
            current_version=r.current_version,
            updated_at=r.updated_at,
            content=r.content,
            created_by=self._created_by(r),
            created_at=r.created_at,
            has_draft=d is not None,
            draft_author=d.created_by if d else None,
            review_comment=review,
        )

    def _item(self, r: m.Rule) -> RuleListItem:
        return RuleListItem(
            id=r.rule_code,
            name=r.name,
            description=r.description or "",
            kind=r.kind,
            status=self._status(r),
            current_version=r.current_version,
            updated_at=r.updated_at,
            draft_author=r.draft.created_by if r.draft else None,
        )

    def _require_author(self, rule: m.Rule, actor: str) -> None:
        if rule.draft and rule.draft.created_by != actor:
            raise Forbidden(
                f"This draft belongs to {rule.draft.created_by}. Only its author can change it."
            )

    # ---------- validation ----------

    def _context(self, exclude_code: str | None, parsed: ParsedRule | None) -> CheckContext:
        rules: dict[str, ParsedRule] = {}
        for r in self.s.scalars(select(m.Rule).where(m.Rule.status != m.SUPERSEDED)):
            if r.rule_code == exclude_code:
                continue
            try:
                rules[r.rule_code] = parse_rule(r.content, self.catalog)
            except ParseError:
                continue
        copies: dict[str, ParsedRule] = {}
        if parsed is not None and parsed.is_copy:
            existing = self.s.scalar(select(m.Rule).where(m.Rule.rule_code == parsed.id))
            if existing is not None and existing.versions:
                try:
                    copies[parsed.id] = parse_rule(existing.versions[-1].content, self.catalog)
                except ParseError:
                    pass
        return CheckContext(self.catalog, rules, copies)

    def validate(
        self, content: str, rule_id: str | None = None, categories: tuple[str, ...] = CATEGORIES
    ) -> ValidationResult:
        parsed, _ = parse_text(content, self.catalog)
        ctx = self._context(rule_id or (parsed.id if parsed else None), parsed)
        rule, issues = run(content, ctx, categories)
        errors, warnings = split(issues)
        return ValidationResult(
            valid=not errors,
            errors=[IssueOut(**i.to_dict()) for i in errors],
            warnings=[IssueOut(**i.to_dict()) for i in warnings],
            checks_run=list(categories) if rule is not None else ["syntax"],
        )

    def _parse_or_fail(self, content: str, expected_id: str | None = None) -> ParsedRule:
        parsed, issues = parse_text(content, self.catalog)
        errors, _ = split(issues)
        if parsed is None or errors:
            raise ValidationFailed(
                "The rule file cannot be read. Fix these and try again.",
                [i.to_dict() for i in errors],
            )
        if expected_id is not None and parsed.id != expected_id:
            raise ValidationFailed(
                f"The id in the file ('{parsed.id}') does not match the rule being changed "
                f"('{expected_id}').",
                [
                    {
                        "severity": "error",
                        "category": "syntax",
                        "section": "header",
                        "rule_id": parsed.id,
                        "message": f"change 'id: {parsed.id}' to 'id: {expected_id}'",
                    }
                ],
            )
        return parsed

    @staticmethod
    def _apply_header(rule: m.Rule, parsed: ParsedRule, content: str) -> None:
        rule.content = content
        rule.name = parsed.name
        rule.description = parsed.one_line()
        rule.kind = parsed.kind
        rule.owner = parsed.owner
        rule.is_copy = parsed.is_copy
        rule.source = parsed.source
        rule.source_version = parsed.source_version

    # ---------- CRUD ----------

    def create(self, content: str, actor: str) -> RuleSaved:
        parsed = self._parse_or_fail(content)
        exists = self.s.scalar(select(m.Rule.id).where(m.Rule.rule_code == parsed.id))
        if exists is not None:
            raise Conflict(
                f"A rule with id '{parsed.id}' already exists. "
                f"Change it with PUT /rules/{parsed.id}."
            )
        rule = m.Rule(id=m.new_id(), rule_code=parsed.id, status=m.DRAFT)
        self._apply_header(rule, parsed, content)
        rule.draft = m.RuleDraft(
            draft_id=m.new_id(), content=content, created_by=actor, status=m.DRAFT
        )
        self.s.add(rule)
        self._audit(rule, "created", actor, name=parsed.name)
        self.s.commit()
        return RuleSaved(rule=self._out(rule), validation=self.validate(content, parsed.id))

    def list_rules(
        self, page: int, page_size: int, status: str | None = None, q: str | None = None
    ) -> Page[RuleListItem]:
        stmt = select(m.Rule).where(m.Rule.status != m.SUPERSEDED)
        if status == "rejected":
            stmt = stmt.where(_rejected_clause())
        elif status == m.DRAFT:
            stmt = stmt.where(m.Rule.status == m.DRAFT, ~_rejected_clause())
        elif status:
            stmt = stmt.where(m.Rule.status == status)
        if q:
            like = f"%{q.lower()}%"
            stmt = stmt.where(
                or_(
                    func.lower(m.Rule.rule_code).like(like),
                    func.lower(m.Rule.name).like(like),
                    func.lower(m.Rule.description).like(like),
                )
            )
        total = self.s.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        rows = self.s.scalars(
            stmt.order_by(m.Rule.rule_code).offset((page - 1) * page_size).limit(page_size)
        ).all()
        return Page[RuleListItem](
            items=[self._item(r) for r in rows], total=total, page=page, page_size=page_size
        )

    def get(self, rule_id: str) -> RuleOut:
        return self._out(self._get(rule_id))

    def update(self, rule_id: str, content: str, actor: str, note: str = "") -> RuleSaved:
        rule = self._get(rule_id)
        if rule.status == m.SUPERSEDED:
            raise Conflict("This rule was withdrawn. Create a new rule instead.")
        if rule.status == m.SUBMITTED:
            raise Conflict(
                "This rule is waiting for review and cannot be edited. "
                "A reviewer must reject it (send it back) first."
            )
        self._require_author(rule, actor)
        parsed = self._parse_or_fail(content, expected_id=rule_id)
        previous = self._status(rule)
        if rule.draft is None:  # a new revision of an approved rule
            rule.draft = m.RuleDraft(
                draft_id=m.new_id(),
                content=content,
                created_by=actor,
                status=m.DRAFT,
                base_version=rule.current_version,
            )
        else:
            d = rule.draft
            d.content = content
            d.status = m.DRAFT
            d.approval = None  # editing clears a rejection; the next submit opens a new approval
            d.approval_id = None
            d.updated_at = datetime.now(UTC)
        self._apply_header(rule, parsed, content)
        rule.status = m.DRAFT
        rule.updated_at = datetime.now(UTC)
        self._audit(rule, "draft_updated", actor, note=note, previous_status=previous)
        self.s.commit()
        return RuleSaved(rule=self._out(rule), validation=self.validate(content, rule_id))

    def delete(self, rule_id: str, actor: str) -> DeleteResult:
        rule = self._get(rule_id)
        if rule.status == m.SUBMITTED:
            raise Conflict("This rule is waiting for review. Ask a reviewer to reject it first.")
        if rule.draft is None:
            raise Conflict("Only drafts can be deleted. Approved versions are permanent.")
        self._require_author(rule, actor)
        if rule.versions:  # discard the revision, go back to the approved text
            last = rule.versions[-1]
            parsed = parse_rule(last.content, self.catalog)
            rule.draft = None
            self._apply_header(rule, parsed, last.content)
            rule.status = m.APPROVED
            rule.updated_at = datetime.now(UTC)
            self._audit(rule, "draft_discarded", actor, back_to_version=last.version_num)
            self.s.commit()
            return DeleteResult(id=rule_id, result="draft_discarded", status=m.APPROVED)
        # A rule that was never approved cannot be hard-deleted: its audit rows reference it
        # (the migration keeps the audit log's foreign key). It is withdrawn instead.
        rule.draft = None
        rule.status = m.SUPERSEDED
        rule.updated_at = datetime.now(UTC)
        self._audit(rule, "draft_deleted", actor)
        self.s.commit()
        return DeleteResult(id=rule_id, result="deleted", status=m.SUPERSEDED)

    # ---------- workflow ----------

    def submit(self, rule_id: str, actor: str, reason: str) -> RuleOut:
        rule = self._get(rule_id)
        status = self._status(rule)
        if status != m.DRAFT:  # a rejected change must be edited before it is resubmitted
            raise Conflict(
                f"Only a draft can be submitted. This rule is '{status}'."
                + (" Edit it first." if status == "rejected" else "")
            )
        self._require_author(rule, actor)
        result = self.validate(rule.content, rule_id)
        if not result.valid:
            raise ValidationFailed(
                "Fix these errors before submitting for approval.",
                [e.model_dump() for e in result.errors],
            )
        assert rule.draft is not None
        approval = m.Approval(id=m.new_id(), submitted_by=actor, status=m.PENDING, summary=reason)
        self.s.add(approval)
        self.s.flush()  # the audit row refers to the approval
        rule.draft.approval = approval
        rule.draft.status = m.SUBMITTED
        rule.status = m.SUBMITTED
        rule.updated_at = datetime.now(UTC)
        self._audit(
            rule,
            "submitted",
            actor,
            approval_id=approval.id,
            reason=reason,
            warnings=len(result.warnings),
        )
        self.s.commit()
        return self._out(rule)

    def _reviewable(self, rule_id: str, actor: str) -> tuple[m.Rule, m.Approval]:
        rule = self._get(rule_id)
        d = rule.draft
        if rule.status != m.SUBMITTED or d is None or d.approval is None:
            raise Conflict(
                f"Only a submitted rule can be reviewed. This rule is '{self._status(rule)}'."
            )
        if d.approval.status != m.PENDING:
            raise Conflict("This submission has already been decided.")
        if d.approval.submitted_by == actor:
            raise Forbidden("You cannot review your own change. Another reviewer must do it.")
        return rule, d.approval

    def approve(self, rule_id: str, actor: str, effective_date: date, comment: str = "") -> RuleOut:
        rule, approval = self._reviewable(rule_id, actor)
        draft = rule.draft
        assert draft is not None
        result = self.validate(rule.content, rule_id)  # checks run again at approval
        if not result.valid:
            raise ValidationFailed(
                "The rule no longer passes the checks, so it cannot be approved.",
                [e.model_dump() for e in result.errors],
            )
        if any(v.effective_date == effective_date for v in rule.versions):
            raise Conflict(f"Another version already takes effect on {effective_date.isoformat()}.")
        version = (rule.current_version or 0) + 1
        parsed = parse_rule(rule.content, self.catalog)
        text = write_rule(replace(parsed, version=version, effective=effective_date.isoformat()))
        stamped = parse_rule(text, self.catalog)
        rule.versions.append(  # append (not just add) so rule.versions stays current
            m.RuleVersion(
                id=m.new_id(),
                version_num=version,
                effective_date=effective_date,
                content=text,
                content_json=parsed_to_json(stamped),
                parser_version=m.PARSER_VERSION,
                created_by=draft.created_by,
                approval_id=approval.id,
                reason=comment or None,
            )
        )
        approval.status = m.APPROVED_DECISION
        self.s.add(
            m.ApprovalDecision(
                id=m.new_id(),
                approval_id=approval.id,
                decided_by=actor,
                decision=m.APPROVED_DECISION,
                reason=comment or None,
                effective_date=effective_date,
                checks_snapshot={"warnings": len(result.warnings)},
            )
        )
        rule.content, rule.status = text, m.APPROVED
        rule.name, rule.description = stamped.name, stamped.one_line()
        rule.draft = None
        rule.updated_at = datetime.now(UTC)
        self._audit(
            rule,
            "approved",
            actor,
            approval_id=approval.id,
            version=version,
            author=draft.created_by,
            effective_date=effective_date.isoformat(),
            comment=comment,
        )
        self.s.commit()
        return self._out(rule)

    def reject(self, rule_id: str, actor: str, reason: str) -> RuleOut:
        rule, approval = self._reviewable(rule_id, actor)
        assert rule.draft is not None
        approval.status = m.REJECTED
        self.s.add(
            m.ApprovalDecision(
                id=m.new_id(),
                approval_id=approval.id,
                decided_by=actor,
                decision=m.REJECTED,
                reason=reason,
            )
        )
        rule.draft.status = m.DRAFT
        rule.status = m.DRAFT
        rule.updated_at = datetime.now(UTC)
        self._audit(
            rule,
            "rejected",
            actor,
            approval_id=approval.id,
            reason=reason,
            author=rule.draft.created_by,
        )
        self.s.commit()
        return self._out(rule)

    # ---------- history ----------

    def versions(self, rule_id: str) -> list[VersionOut]:
        rule = self._get(rule_id)
        out = []
        for v in reversed(rule.versions):
            decision = v.approval.decision if v.approval else None
            out.append(
                VersionOut(
                    version_num=v.version_num,
                    effective_date=v.effective_date,
                    content=v.content,
                    created_by=v.created_by,
                    approved_by=decision.decided_by if decision else "seed",
                    comment=v.reason or "",
                    created_at=v.created_at,
                )
            )
        return out

    def audit(self, rule_id: str, limit: int = 200, offset: int = 0) -> list[AuditOut]:
        rule = self._get(rule_id)
        rows = self.s.scalars(
            select(m.RuleAuditLog)
            .where(m.RuleAuditLog.rule_id == rule.id)
            .order_by(m.RuleAuditLog.timestamp, m.RuleAuditLog.id)
            .offset(offset)
            .limit(limit)
        ).all()
        return [
            AuditOut(
                id=r.id,
                action=r.action,
                actor=r.actor,
                timestamp=r.timestamp,
                details=r.details or {},
            )
            for r in rows
        ]
