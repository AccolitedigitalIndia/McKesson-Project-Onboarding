"""Business logic: CRUD, drafts, versions, status workflow, validation and audit trail.

Every change writes an audit row in the same transaction. Approved versions are immutable:
rows in rule_versions are only inserted.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from functools import lru_cache
from typing import Any

from rule_schema import Rule as ParsedRule
from rule_schema import RuleParseError, parse_rule, write_rule
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from . import models as m
from .domain.catalog import Catalog, load_catalog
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
from .validators import CATEGORIES, CatalogAdapter, ValidationContext, check_syntax
from .validators import validate as run_validation
from .validators.issues import Category


@lru_cache
def get_catalog() -> Catalog:
    return load_catalog()


def one_line(rule: ParsedRule) -> str:
    """The first paragraph of What It Does, on one line (the rule's short description)."""
    return rule.what_it_does.split("\n\n")[0].replace("\n", " ").strip()


class RuleService:
    def __init__(self, session: Session, catalog: Catalog | None = None):
        self.s = session
        self.catalog = catalog or get_catalog()

    # ---------- helpers ----------

    def _get(self, rule_id: str) -> m.Rule:
        rule = self.s.get(m.Rule, rule_id)
        if rule is None:
            raise NotFound(f"Rule '{rule_id}' does not exist")
        return rule

    def _audit(self, rule_id: str, action: str, actor: str, **details: Any) -> None:
        self.s.add(m.RuleAuditLog(rule_id=rule_id, action=action, actor=actor, details=details))

    def _out(self, r: m.Rule) -> RuleOut:
        d = r.draft
        return RuleOut(
            id=r.id,
            name=r.name,
            description=r.description,
            kind=r.kind,
            status=r.status,
            current_version=r.current_version,
            updated_at=r.updated_at,
            content=r.content,
            created_by=r.created_by,
            created_at=r.created_at,
            has_draft=d is not None,
            draft_author=d.created_by if d else None,
            review_comment=d.review_comment if d else "",
        )

    @staticmethod
    def _item(r: m.Rule) -> RuleListItem:
        return RuleListItem(
            id=r.id,
            name=r.name,
            description=r.description,
            kind=r.kind,
            status=r.status,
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

    def _context(self, exclude_id: str | None, parsed: ParsedRule | None) -> ValidationContext:
        """The catalog, every other stored rule and list, and (for a read-only copy) its
        approved text. Stored text that no longer reads (an older format) is skipped."""
        rules: dict[str, ParsedRule] = {}
        for r in self.s.scalars(select(m.Rule)):
            if r.id == exclude_id:
                continue
            try:
                rules[r.id] = parse_rule(r.content)
            except RuleParseError:
                continue
        stored: dict[str, ParsedRule] = {}
        if parsed is not None and parsed.metadata.source is not None:
            existing = self.s.get(m.Rule, parsed.metadata.id)
            if existing is not None and existing.versions:
                try:
                    stored[parsed.metadata.id] = parse_rule(existing.versions[-1].content)
                except RuleParseError:
                    pass
        return ValidationContext(CatalogAdapter(self.catalog), rules, stored)

    def validate(
        self, content: str, rule_id: str | None = None, categories: Sequence[Category] = CATEGORIES
    ) -> ValidationResult:
        parsed, _ = check_syntax(content)
        ctx = self._context(rule_id or (parsed.metadata.id if parsed else None), parsed)
        report = run_validation(content, ctx, categories)
        return ValidationResult(
            valid=report.valid,
            errors=[IssueOut(**i.to_dict()) for i in report.errors],
            warnings=[IssueOut(**i.to_dict()) for i in report.warnings],
            checks_run=report.checks_run,
        )

    def _parse_or_fail(self, content: str, expected_id: str | None = None) -> ParsedRule:
        parsed, issues = check_syntax(content)
        if parsed is None:
            raise ValidationFailed(
                "The rule file cannot be read. Fix these and try again.",
                [i.to_dict() for i in issues],
            )
        if expected_id is not None and parsed.metadata.id != expected_id:
            raise ValidationFailed(
                f"The id in the file ('{parsed.metadata.id}') does not match the rule being "
                f"changed ('{expected_id}').",
                [
                    {
                        "severity": "error",
                        "category": "syntax",
                        "section": "header",
                        "rule_id": parsed.metadata.id,
                        "message": f"change 'id: {parsed.metadata.id}' to 'id: {expected_id}'",
                    }
                ],
            )
        return parsed

    # ---------- CRUD ----------

    def create(self, content: str, actor: str) -> RuleSaved:
        parsed = self._parse_or_fail(content)
        if self.s.get(m.Rule, parsed.metadata.id) is not None:
            raise Conflict(
                f"A rule with id '{parsed.metadata.id}' already exists. "
                f"Change it with PUT /rules/{parsed.metadata.id}."
            )
        rule = m.Rule(
            id=parsed.metadata.id,
            name=parsed.metadata.name,
            description=one_line(parsed),
            content=content,
            status="draft",
            kind=parsed.metadata.kind,
            created_by=actor,
        )
        rule.draft = m.RuleDraft(content=content, created_by=actor)
        self.s.add(rule)
        self._audit(rule.id, "created", actor, name=parsed.metadata.name)
        self.s.commit()
        return RuleSaved(rule=self._out(rule), validation=self.validate(content, rule.id))

    def list_rules(
        self, page: int, page_size: int, status: str | None = None, q: str | None = None
    ) -> Page[RuleListItem]:
        stmt = select(m.Rule)
        if status:
            stmt = stmt.where(m.Rule.status == status)
        if q:
            like = f"%{q.lower()}%"
            stmt = stmt.where(
                or_(
                    func.lower(m.Rule.id).like(like),
                    func.lower(m.Rule.name).like(like),
                    func.lower(m.Rule.description).like(like),
                )
            )
        total = self.s.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        rows = self.s.scalars(
            stmt.order_by(m.Rule.id).offset((page - 1) * page_size).limit(page_size)
        ).all()
        return Page[RuleListItem](
            items=[self._item(r) for r in rows], total=total, page=page, page_size=page_size
        )

    def get(self, rule_id: str) -> RuleOut:
        return self._out(self._get(rule_id))

    def update(self, rule_id: str, content: str, actor: str, note: str = "") -> RuleSaved:
        rule = self._get(rule_id)
        if rule.status == "submitted":
            raise Conflict(
                "This rule is waiting for review and cannot be edited. "
                "A reviewer must reject it (send it back) first."
            )
        self._require_author(rule, actor)
        parsed = self._parse_or_fail(content, expected_id=rule_id)
        previous = rule.status
        if rule.draft is None:  # a new revision of an approved rule
            rule.draft = m.RuleDraft(content=content, created_by=actor)
        else:
            rule.draft.content = content
        rule.content = content
        rule.status = "draft"
        rule.name, rule.description, rule.kind = (
            parsed.metadata.name,
            one_line(parsed),
            parsed.metadata.kind,
        )
        self._audit(rule_id, "draft_updated", actor, note=note, previous_status=previous)
        self.s.commit()
        return RuleSaved(rule=self._out(rule), validation=self.validate(content, rule_id))

    def delete(self, rule_id: str, actor: str) -> DeleteResult:
        rule = self._get(rule_id)
        if rule.status == "submitted":
            raise Conflict("This rule is waiting for review. Ask a reviewer to reject it first.")
        if rule.draft is None:
            raise Conflict("Only drafts can be deleted. Approved versions are permanent.")
        self._require_author(rule, actor)
        if rule.versions:  # discard the revision, go back to the approved text
            last = rule.versions[-1]
            parsed = parse_rule(last.content)
            rule.draft = None
            rule.content, rule.status = last.content, "approved"
            rule.name, rule.description, rule.kind = (
                parsed.metadata.name,
                one_line(parsed),
                parsed.metadata.kind,
            )
            self._audit(rule_id, "draft_discarded", actor, back_to_version=last.version_num)
            self.s.commit()
            return DeleteResult(id=rule_id, result="draft_discarded", status="approved")
        self._audit(rule_id, "draft_deleted", actor)
        self.s.delete(rule)
        self.s.commit()
        return DeleteResult(id=rule_id, result="deleted")

    # ---------- workflow ----------

    def submit(self, rule_id: str, actor: str, reason: str) -> RuleOut:
        rule = self._get(rule_id)
        if rule.status != "draft":
            raise Conflict(
                f"Only a draft can be submitted. This rule is '{rule.status}'."
                + (" Edit it first." if rule.status == "rejected" else "")
            )
        self._require_author(rule, actor)
        result = self.validate(rule.content, rule_id)
        if not result.valid:
            raise ValidationFailed(
                "Fix these errors before submitting for approval.",
                [e.model_dump() for e in result.errors],
            )
        assert rule.draft is not None
        rule.status = "submitted"
        rule.draft.submit_reason, rule.draft.review_comment = reason, ""
        self._audit(rule_id, "submitted", actor, reason=reason, warnings=len(result.warnings))
        self.s.commit()
        return self._out(rule)

    def _reviewable(self, rule_id: str, actor: str) -> m.Rule:
        rule = self._get(rule_id)
        if rule.status != "submitted" or rule.draft is None:
            raise Conflict(f"Only a submitted rule can be reviewed. This rule is '{rule.status}'.")
        if rule.draft.created_by == actor:
            raise Forbidden("You cannot review your own change. Another reviewer must do it.")
        return rule

    def approve(self, rule_id: str, actor: str, effective_date: date, comment: str = "") -> RuleOut:
        rule = self._reviewable(rule_id, actor)
        draft = rule.draft
        assert draft is not None
        result = self.validate(rule.content, rule_id)  # checks run again at approval
        if not result.valid:
            raise ValidationFailed(
                "The rule no longer passes the checks, so it cannot be approved.",
                [e.model_dump() for e in result.errors],
            )
        version = (rule.current_version or 0) + 1
        parsed = parse_rule(rule.content)
        stamped = parsed.metadata.model_copy(
            update={"version": version, "effective": effective_date.isoformat()}
        )
        text = write_rule(parsed.model_copy(update={"metadata": stamped}))
        rule.versions.append(
            m.RuleVersion(
                rule_id=rule_id,
                version_num=version,
                effective_date=effective_date,
                content=text,
                created_by=draft.created_by,
                approved_by=actor,
                comment=comment,
            )
        )
        rule.content, rule.status = text, "approved"
        rule.draft = None
        self._audit(
            rule_id,
            "approved",
            actor,
            version=version,
            author=draft.created_by,
            effective_date=effective_date.isoformat(),
            comment=comment,
        )
        self.s.commit()
        return self._out(rule)

    def reject(self, rule_id: str, actor: str, reason: str) -> RuleOut:
        rule = self._reviewable(rule_id, actor)
        assert rule.draft is not None
        rule.status = "rejected"
        rule.draft.review_comment = reason
        self._audit(rule_id, "rejected", actor, reason=reason, author=rule.draft.created_by)
        self.s.commit()
        return self._out(rule)

    # ---------- history ----------

    def versions(self, rule_id: str) -> list[VersionOut]:
        rule = self._get(rule_id)
        return [
            VersionOut(
                version_num=v.version_num,
                effective_date=v.effective_date,
                content=v.content,
                created_by=v.created_by,
                approved_by=v.approved_by,
                comment=v.comment,
                created_at=v.created_at,
            )
            for v in reversed(rule.versions)
        ]

    def audit(self, rule_id: str, limit: int = 200, offset: int = 0) -> list[AuditOut]:
        rows = self.s.scalars(
            select(m.RuleAuditLog)
            .where(m.RuleAuditLog.rule_id == rule_id)
            .order_by(m.RuleAuditLog.timestamp, m.RuleAuditLog.id)
            .offset(offset)
            .limit(limit)
        ).all()
        if not rows and self.s.get(m.Rule, rule_id) is None:
            raise NotFound(f"Rule '{rule_id}' has no history")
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
