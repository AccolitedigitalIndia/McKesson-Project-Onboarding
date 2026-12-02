"""Business logic: CRUD, drafts, versions, status workflow, validation and audit trail.

The rules are stored in the config schema (config.rule, config.rule_version,
config.config_change_log); see store.py for how a rule file and a status map onto those rows.
Every change writes one audit row in the same transaction. Approved versions are immutable (a
database trigger), so a revision is always a new version row.
"""

from __future__ import annotations

import re
from collections import defaultdict
from dataclasses import replace
from datetime import UTC, date, datetime
from functools import lru_cache
from typing import Any

from mckesson_db.models import ConfigChangeLog, ConfigRule, ConfigRuleVersion
from mckesson_db.workflow_constants import VersionStatus
from sqlalchemy import select
from sqlalchemy.orm import Session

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
from .store import (
    audit_row,
    config_kind,
    current_version,
    latest_version_no,
    new_expression,
    open_version,
    rule_status,
    shown_version,
    version_row,
)
from .users import Actor, display_names

# The rule id is the public id of the rule and a config.rule_key (migration 0011).
RULE_KEY = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


@lru_cache
def get_catalog() -> Catalog:
    return load_catalog()


class RuleService:
    def __init__(self, session: Session, catalog: Catalog | None = None):
        self.s = session
        self.catalog = catalog or get_catalog()

    # ---------- lookups ----------

    def _rule(self, rule_key: str) -> ConfigRule:
        rule = self.s.scalar(select(ConfigRule).where(ConfigRule.rule_key == rule_key))
        if rule is None:
            raise NotFound(f"Rule '{rule_key}' does not exist")
        return rule

    def _snapshot(self) -> list[tuple[ConfigRule, list[ConfigRuleVersion]]]:
        """Every rule with its versions (oldest first), in two queries."""
        rules = list(self.s.scalars(select(ConfigRule).order_by(ConfigRule.rule_key)))
        by_rule: dict[Any, list[ConfigRuleVersion]] = defaultdict(list)
        for version in self.s.scalars(
            select(ConfigRuleVersion).order_by(ConfigRuleVersion.version_no)
        ):
            by_rule[version.rule_uid].append(version)
        return [(rule, by_rule.get(rule.uid, [])) for rule in rules]

    def _versions(self, rule: ConfigRule) -> list[ConfigRuleVersion]:
        return list(
            self.s.scalars(
                select(ConfigRuleVersion)
                .where(ConfigRuleVersion.rule_uid == rule.uid)
                .order_by(ConfigRuleVersion.version_no)
            )
        )

    @staticmethod
    def _new_version(
        rule: ConfigRule,
        expression: dict[str, Any],
        *,
        version_no: int,
        status: VersionStatus,
        actor: Actor,
    ) -> ConfigRuleVersion:
        version = version_row(expression, version_no, status, actor.uid)
        version.rule_uid = rule.uid
        return version

    def _require_author(self, open_: ConfigRuleVersion | None, actor: Actor) -> None:
        if open_ is not None and open_.created_by != actor.uid:
            author = display_names(self.s, [open_.created_by]).get(open_.created_by, "another user")
            raise Forbidden(f"This draft belongs to {author}. Only its author can change it.")

    @staticmethod
    def _content_of(versions: list[ConfigRuleVersion]) -> str:
        shown = shown_version(versions)
        return shown.expression["markdown"] if shown is not None else ""

    # ---------- output ----------

    def _out(
        self, rule: ConfigRule, versions: list[ConfigRuleVersion], names: dict[Any, str]
    ) -> RuleOut:
        open_ = open_version(versions)
        current = current_version(versions)
        shown = shown_version(versions) or versions[-1]
        return RuleOut(
            id=rule.rule_key,
            name=rule.name,
            description=rule.description or "",
            kind=shown.expression["kind"],
            status=rule_status(versions),
            current_version=current.version_no if current else None,
            updated_at=rule.updated_at,
            content=shown.expression["markdown"],
            created_by=names.get(rule.created_by, "unknown"),
            created_at=rule.created_at,
            has_draft=open_ is not None,
            draft_author=names.get(open_.created_by) if open_ else None,
            review_comment=(open_.expression.get("review_comment") or "") if open_ else "",
        )

    def _item(
        self, rule: ConfigRule, versions: list[ConfigRuleVersion], names: dict[Any, str]
    ) -> RuleListItem:
        open_ = open_version(versions)
        current = current_version(versions)
        shown = shown_version(versions) or versions[-1]
        return RuleListItem(
            id=rule.rule_key,
            name=rule.name,
            description=rule.description or "",
            kind=shown.expression["kind"],
            status=rule_status(versions),
            current_version=current.version_no if current else None,
            updated_at=rule.updated_at,
            draft_author=names.get(open_.created_by) if open_ else None,
        )

    # ---------- validation ----------

    def _context(self, exclude_key: str | None, parsed: ParsedRule | None) -> CheckContext:
        rules: dict[str, ParsedRule] = {}
        copies: dict[str, ParsedRule] = {}
        for rule, versions in self._snapshot():
            if rule.rule_key == exclude_key or not versions:
                continue
            try:
                rules[rule.rule_key] = parse_rule(self._content_of(versions), self.catalog)
            except ParseError:
                continue
            if parsed is not None and parsed.is_copy and rule.rule_key == parsed.id:
                current = current_version(versions)
                if current is not None:
                    try:
                        copies[parsed.id] = parse_rule(current.expression["markdown"], self.catalog)
                    except ParseError:
                        pass
        return CheckContext(self.catalog, rules, copies)

    def validate(
        self, content: str, rule_key: str | None = None, categories: tuple[str, ...] = CATEGORIES
    ) -> ValidationResult:
        parsed, _ = parse_text(content, self.catalog)
        ctx = self._context(rule_key or (parsed.id if parsed else None), parsed)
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
        if not RULE_KEY.match(parsed.id):
            raise ValidationFailed(
                f"The id '{parsed.id}' can only contain lower-case letters, digits, '-' and '_'.",
                [
                    {
                        "severity": "error",
                        "category": "syntax",
                        "section": "header",
                        "rule_id": parsed.id,
                        "message": "use lower-case letters, digits, '-' and '_' in the id",
                    }
                ],
            )
        return parsed

    def _apply_header(self, rule: ConfigRule, parsed: ParsedRule, actor: Actor) -> None:
        rule.name = parsed.name
        rule.description = parsed.one_line()
        rule.kind = config_kind(parsed.kind)
        rule.owner_function = parsed.owner or "unassigned"
        rule.updated_by = actor.uid

    # ---------- CRUD ----------

    def create(self, content: str, actor: Actor) -> RuleSaved:
        parsed = self._parse_or_fail(content)
        if self.s.scalar(select(ConfigRule.uid).where(ConfigRule.rule_key == parsed.id)):
            raise Conflict(
                f"A rule with id '{parsed.id}' already exists. "
                f"Change it with PUT /rules/{parsed.id}."
            )
        rule = ConfigRule(
            rule_key=parsed.id,
            name=parsed.name,
            description=parsed.one_line(),
            kind=config_kind(parsed.kind),
            owner_function=parsed.owner or "unassigned",
            created_by=actor.uid,
            updated_by=actor.uid,
        )
        self.s.add(rule)
        self.s.flush()  # the rule's uid is needed by its first version
        self.s.add(
            self._new_version(
                rule,
                new_expression(content, parsed.kind),
                version_no=1,
                status=VersionStatus.DRAFT,
                actor=actor,
            )
        )
        self.s.add(audit_row(actor.uid, "created", parsed.id, rule.uid, name=parsed.name))
        self.s.commit()
        return self._saved(rule.rule_key)

    def list_rules(
        self, page: int, page_size: int, status: str | None = None, q: str | None = None
    ) -> Page[RuleListItem]:
        snapshot = self._snapshot()
        names = display_names(self.s, _uids(snapshot))
        rows = []
        for rule, versions in snapshot:
            if not versions:
                continue
            if status and rule_status(versions) != status:
                continue
            if q:
                needle = q.lower()
                haystack = f"{rule.rule_key} {rule.name} {rule.description or ''}".lower()
                if needle not in haystack:
                    continue
            rows.append(self._item(rule, versions, names))
        total = len(rows)
        start = (page - 1) * page_size
        return Page[RuleListItem](
            items=rows[start : start + page_size],
            total=total,
            page=page,
            page_size=page_size,
        )

    def get(self, rule_key: str) -> RuleOut:
        return self._detail(rule_key)

    def _detail(self, rule_key: str) -> RuleOut:
        rule = self._rule(rule_key)
        versions = self._versions(rule)
        return self._out(rule, versions, display_names(self.s, _uids([(rule, versions)])))

    def _saved(self, rule_key: str) -> RuleSaved:
        rule = self._rule(rule_key)
        versions = self._versions(rule)
        return RuleSaved(
            rule=self._detail(rule_key),
            validation=self.validate(self._content_of(versions), rule_key),
        )

    def update(self, rule_key: str, content: str, actor: Actor, note: str = "") -> RuleSaved:
        rule = self._rule(rule_key)
        versions = self._versions(rule)
        open_ = open_version(versions)
        previous = rule_status(versions)
        if previous == "submitted":
            raise Conflict(
                "This rule is waiting for review and cannot be edited. "
                "A reviewer must reject it (send it back) first."
            )
        self._require_author(open_, actor)
        parsed = self._parse_or_fail(content, expected_id=rule_key)
        if open_ is None:  # a new revision of an approved rule
            version = self._new_version(
                rule,
                new_expression(content, parsed.kind),
                version_no=latest_version_no(versions) + 1,
                status=VersionStatus.DRAFT,
                actor=actor,
            )
            self.s.add(version)
        else:  # the draft is updated; the review comment stays until the next submit
            open_.expression = new_expression(
                content,
                parsed.kind,
                submit_reason=open_.expression.get("submit_reason", ""),
                review_comment=open_.expression.get("review_comment", ""),
                rejected=False,
            )
            open_.updated_by = actor.uid
            version = open_
        self._apply_header(rule, parsed, actor)
        self.s.flush()
        self.s.add(
            audit_row(
                actor.uid,
                "draft_updated",
                rule_key,
                version.uid,
                reason=note,
                previous_status=previous,
            )
        )
        self.s.commit()
        return self._saved(rule_key)

    def delete(self, rule_key: str, actor: Actor) -> DeleteResult:
        rule = self._rule(rule_key)
        versions = self._versions(rule)
        open_ = open_version(versions)
        current = current_version(versions)
        if open_ is not None and open_.status == VersionStatus.IN_REVIEW:
            raise Conflict("This rule is waiting for review. Ask a reviewer to reject it first.")
        if open_ is None:
            raise Conflict("Only drafts can be deleted. Approved versions are permanent.")
        self._require_author(open_, actor)
        rule_uid, open_uid = rule.uid, open_.uid
        if current is not None:  # discard the revision, go back to the approved text
            parsed = parse_rule(current.expression["markdown"], self.catalog)
            self.s.delete(open_)
            self._apply_header(rule, parsed, actor)
            self.s.flush()
            self.s.add(
                audit_row(
                    actor.uid,
                    "draft_discarded",
                    rule_key,
                    open_uid,
                    back_to_version=current.version_no,
                )
            )
            self.s.commit()
            return DeleteResult(id=rule_key, result="draft_discarded", status="approved")
        # the rule was never approved: the rule and its only version go
        self.s.add(audit_row(actor.uid, "draft_deleted", rule_key, rule_uid))
        self.s.delete(open_)
        self.s.delete(rule)
        self.s.commit()
        return DeleteResult(id=rule_key, result="deleted")

    # ---------- workflow ----------

    def submit(self, rule_key: str, actor: Actor, reason: str) -> RuleOut:
        rule = self._rule(rule_key)
        versions = self._versions(rule)
        status = rule_status(versions)
        if status != "draft":
            raise Conflict(
                f"Only a draft can be submitted. This rule is '{status}'."
                + (" Edit it first." if status == "rejected" else "")
            )
        open_ = open_version(versions)
        assert open_ is not None
        self._require_author(open_, actor)
        result = self.validate(open_.expression["markdown"], rule_key)
        if not result.valid:
            raise ValidationFailed(
                "Fix these errors before submitting for approval.",
                [e.model_dump() for e in result.errors],
            )
        open_.status = VersionStatus.IN_REVIEW
        open_.expression = new_expression(
            open_.expression["markdown"],
            open_.expression["kind"],
            submit_reason=reason,
        )
        open_.updated_by = actor.uid
        self.s.flush()
        self.s.add(
            audit_row(
                actor.uid,
                "submitted",
                rule_key,
                open_.uid,
                reason=reason,
                warnings=len(result.warnings),
            )
        )
        self.s.commit()
        return self._saved(rule_key).rule

    def _reviewable(self, rule_key: str, actor: Actor) -> tuple[ConfigRule, ConfigRuleVersion]:
        rule = self._rule(rule_key)
        versions = self._versions(rule)
        status = rule_status(versions)
        open_ = open_version(versions)
        if status != "submitted" or open_ is None:
            raise Conflict(f"Only a submitted rule can be reviewed. This rule is '{status}'.")
        if open_.created_by == actor.uid:
            raise Forbidden("You cannot review your own change. Another reviewer must do it.")
        return rule, open_

    def approve(
        self, rule_key: str, actor: Actor, effective_date: date, comment: str = ""
    ) -> RuleOut:
        rule, open_ = self._reviewable(rule_key, actor)
        result = self.validate(open_.expression["markdown"], rule_key)  # checks run again
        if not result.valid:
            raise ValidationFailed(
                "The rule no longer passes the checks, so it cannot be approved.",
                [e.model_dump() for e in result.errors],
            )
        parsed = parse_rule(open_.expression["markdown"], self.catalog)
        text = write_rule(
            replace(parsed, version=open_.version_no, effective=effective_date.isoformat())
        )
        open_.status = VersionStatus.APPROVED
        open_.approved_by = actor.uid
        open_.approved_at = datetime.now(UTC)
        open_.expression = new_expression(
            text,
            parsed.kind,
            effective_date=effective_date.isoformat(),
            submit_reason=open_.expression.get("submit_reason", ""),
            approval_comment=comment,
        )
        open_.updated_by = actor.uid
        self._apply_header(rule, parsed, actor)
        self.s.flush()
        self.s.add(
            audit_row(
                actor.uid,
                "approved",
                rule_key,
                open_.uid,
                reason=comment,
                version=open_.version_no,
                effective_date=effective_date.isoformat(),
            )
        )
        self.s.commit()
        return self._saved(rule_key).rule

    def reject(self, rule_key: str, actor: Actor, reason: str) -> RuleOut:
        rule, open_ = self._reviewable(rule_key, actor)
        open_.status = VersionStatus.DRAFT
        open_.expression = {
            **open_.expression,
            "rejected": True,
            "review_comment": reason,
        }
        open_.updated_by = actor.uid
        self.s.flush()
        self.s.add(audit_row(actor.uid, "rejected", rule_key, open_.uid, reason=reason))
        self.s.commit()
        return self._saved(rule_key).rule

    def publish(self, rule_key: str, actor: Actor) -> RuleOut:
        """Make the latest approved version the live one. The version it replaces is retired."""
        rule = self._rule(rule_key)
        versions = self._versions(rule)
        current = current_version(versions)
        if current is None or current.status != VersionStatus.APPROVED:
            raise Conflict("Only an approved version can be published.")
        for version in versions:
            if version.status == VersionStatus.PUBLISHED:
                version.status = VersionStatus.RETIRED
                version.updated_by = actor.uid
        current.status = VersionStatus.PUBLISHED
        current.updated_by = actor.uid
        self._apply_header(rule, parse_rule(current.expression["markdown"], self.catalog), actor)
        self.s.flush()
        self.s.add(
            audit_row(actor.uid, "published", rule_key, current.uid, version=current.version_no)
        )
        self.s.commit()
        return self._saved(rule_key).rule

    # ---------- history ----------

    def versions(self, rule_key: str) -> list[VersionOut]:
        rule = self._rule(rule_key)
        live = [
            v
            for v in self._versions(rule)
            if v.status in (VersionStatus.APPROVED, VersionStatus.PUBLISHED, VersionStatus.RETIRED)
        ]
        names = display_names(self.s, [uid for v in live for uid in (v.created_by, v.approved_by)])
        return [
            VersionOut(
                version_num=v.version_no,
                effective_date=date.fromisoformat(v.expression["effective_date"]),
                content=v.expression["markdown"],
                created_by=names.get(v.created_by, "unknown"),
                approved_by=names.get(v.approved_by, "unknown"),
                comment=v.expression.get("approval_comment") or "",
                created_at=v.created_at,
            )
            for v in reversed(live)
        ]

    def audit(self, rule_key: str, limit: int = 200, offset: int = 0) -> list[AuditOut]:
        rows = self.s.scalars(
            select(ConfigChangeLog)
            .where(ConfigChangeLog.new_values["rule_key"].astext == rule_key)
            .order_by(ConfigChangeLog.created_at, ConfigChangeLog.uid)
            .offset(offset)
            .limit(limit)
        ).all()
        rule_exists = self.s.scalar(select(ConfigRule.uid).where(ConfigRule.rule_key == rule_key))
        if not rows and rule_exists is None:
            raise NotFound(f"Rule '{rule_key}' has no history")
        names = display_names(self.s, [r.created_by for r in rows])
        return [
            AuditOut(
                id=str(r.uid),
                action=(r.new_values or {}).get("event", r.action),
                actor=names.get(r.created_by, "unknown"),
                timestamp=r.created_at,
                details={k: v for k, v in (r.new_values or {}).items() if k != "event"},
            )
            for r in rows
        ]


def _uids(snapshot: list[tuple[ConfigRule, list[ConfigRuleVersion]]]) -> set[Any]:
    uids: set[Any] = set()
    for rule, versions in snapshot:
        uids.add(rule.created_by)
        for version in versions:
            uids.update({version.created_by, version.approved_by})
    return {uid for uid in uids if uid is not None}
