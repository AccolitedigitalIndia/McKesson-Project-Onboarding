"""Business logic: CRUD, drafts, versions, status workflow, validation and audit trail.

The rules live in the `config` schema (see models.py). The rule editor's states map onto it:

* draft      -> config rule_version status 'draft',     expression["state"] = 'draft'
* submitted  -> config rule_version status 'in_review', expression["state"] = 'submitted'
* rejected   -> config rule_version status 'draft',     expression["state"] = 'rejected'
* approved   -> config rule_version status 'approved' (immutable: database trigger)

There is at most one open change per rule, and it is always the highest version_no. Every change
writes an audit row in the same transaction.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import replace
from datetime import UTC, date, datetime
from functools import lru_cache
from typing import Any

from onboard_logging import get_logger
from sqlalchemy import func, select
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

log = get_logger(__name__)

# The system user: the account that acts when no person is known. A row of onboard."user",
# seeded by migration 0003 (the same uid as mckesson_db.constants.SYSTEM_USER_UID).
SYSTEM_USER_UID = uuid.UUID("ffffffff-ffff-ffff-ffff-ffffffffffff")

# The rule editor's kinds, as the config schema's coarse kinds.
CONFIG_KIND = {
    "decision rule": "decision",
    "data requirement": "decision",
    "data validation": "condition",
    "list": "decision",
}

# The config audit action for each rule editor action. Anything else is recorded as 'update'.
CONFIG_ACTION = {
    "created": "insert",
    "seeded": "insert",
    "approved": "approve",
    "draft_deleted": "delete",
}

# Rule ids are written with hyphens; config.rule.rule_key uses underscores.
ID_PATTERN = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
AUDIT_NAMESPACE = uuid.NAMESPACE_URL


def rule_key(rule_id: str) -> str:
    return rule_id.replace("-", "_")


def rule_id_of(key: str) -> str:
    return key.replace("_", "-")


def audit_row_uid(key: str) -> uuid.UUID:
    """The audit trail of a rule is found by this uid, so it survives the rule being deleted."""
    return uuid.uuid5(AUDIT_NAMESPACE, f"onboard-rules:{key}")


def parsed_summary(parsed: ParsedRule) -> dict[str, Any]:
    return {
        "id": parsed.id,
        "name": parsed.name,
        "kind": parsed.kind,
        "owner": parsed.owner,
        "version": parsed.version,
        "effective": parsed.effective,
    }


def expression_of(
    content: str,
    parsed: ParsedRule,
    *,
    state: str,
    author: str,
    approver: str | None = None,
    effective: str | None = None,
    comment: str = "",
    submit_reason: str = "",
    review_comment: str = "",
) -> dict[str, Any]:
    return {
        "markdown": content,
        "parsed": parsed_summary(parsed),
        "poc_kind": parsed.kind,
        "state": state,
        "effective_date": effective,
        "author": author,
        "approver": approver,
        "comment": comment,
        "submit_reason": submit_reason,
        "review_comment": review_comment,
    }


def add_audit(
    session: Session,
    rule_id: str,
    action: str,
    actor: str,
    actor_uid: uuid.UUID,
    **details: Any,
) -> None:
    key = rule_key(rule_id)
    reason = details.get("reason") or details.get("comment") or None
    session.add(
        m.ConfigChangeLog(
            created_by=actor_uid,
            table_name=f"{m.CONFIG_SCHEMA}.rule",
            row_uid=audit_row_uid(key),
            action=CONFIG_ACTION.get(action, "update"),
            new_values={"rule_key": key, "poc_action": action, "actor": actor, **details},
            reason=str(reason) if reason else None,
        )
    )


@lru_cache
def get_catalog() -> Catalog:
    return load_catalog()


class RuleService:
    def __init__(self, session: Session, catalog: Catalog | None = None):
        self.s = session
        self.catalog = catalog or get_catalog()

    # ---------- rows ----------

    def _row(self, rule_id: str) -> m.Rule | None:
        return self.s.scalar(select(m.Rule).where(m.Rule.rule_key == rule_key(rule_id)))

    def _get(self, rule_id: str) -> m.Rule:
        rule = self._row(rule_id)
        if rule is None:
            raise NotFound(f"Rule '{rule_id}' does not exist")
        return rule

    def _versions(self, rule: m.Rule) -> list[m.RuleVersion]:
        return list(
            self.s.scalars(
                select(m.RuleVersion)
                .where(m.RuleVersion.rule_uid == rule.uid)
                .order_by(m.RuleVersion.version_no)
            )
        )

    @staticmethod
    def _open(versions: list[m.RuleVersion]) -> m.RuleVersion | None:
        """The open change (draft, submitted or rejected), if the latest version is not approved."""
        if versions and versions[-1].status != "approved":
            return versions[-1]
        return None

    @staticmethod
    def _approved(versions: list[m.RuleVersion]) -> list[m.RuleVersion]:
        return [v for v in versions if v.status == "approved"]

    @classmethod
    def _status(cls, versions: list[m.RuleVersion]) -> str:
        open_ = cls._open(versions)
        return open_.expression["state"] if open_ else "approved"

    def _audit(self, rule_id: str, action: str, actor: uuid.UUID, **details: Any) -> None:
        add_audit(self.s, rule_id, action, str(actor), actor, **details)

    # ---------- views ----------

    def _out(self, rule: m.Rule) -> RuleOut:
        versions = self._versions(rule)
        cur, open_ = versions[-1], self._open(versions)
        approved = self._approved(versions)
        d = open_.expression if open_ else {}
        return RuleOut(
            id=rule_id_of(rule.rule_key),
            name=rule.name,
            description=rule.description or "",
            kind=cur.expression["poc_kind"],
            status=self._status(versions),
            current_version=approved[-1].version_no if approved else None,
            updated_at=rule.updated_at,
            content=cur.expression["markdown"],
            created_by=versions[0].expression["author"],
            created_at=rule.created_at,
            has_draft=open_ is not None,
            draft_author=d.get("author"),
            review_comment=d.get("review_comment", ""),
        )

    def _item(self, rule: m.Rule) -> RuleListItem:
        versions = self._versions(rule)
        cur, open_ = versions[-1], self._open(versions)
        approved = self._approved(versions)
        return RuleListItem(
            id=rule_id_of(rule.rule_key),
            name=rule.name,
            description=rule.description or "",
            kind=cur.expression["poc_kind"],
            status=self._status(versions),
            current_version=approved[-1].version_no if approved else None,
            updated_at=rule.updated_at,
            draft_author=open_.expression.get("author") if open_ else None,
        )

    @staticmethod
    def _require_author(open_: m.RuleVersion, actor: uuid.UUID) -> None:
        """Only the draft's author (the same user uid, never a name) may change it."""
        if open_.expression["author"] != str(actor):
            raise Forbidden("This draft belongs to another author. Only its author can change it.")

    # ---------- validation ----------

    def _context(self, exclude_id: str | None, parsed: ParsedRule | None) -> CheckContext:
        rules: dict[str, ParsedRule] = {}
        for r in self.s.scalars(select(m.Rule)):
            rid = rule_id_of(r.rule_key)
            if rid == exclude_id:
                continue
            try:
                rules[rid] = parse_rule(self._versions(r)[-1].expression["markdown"], self.catalog)
            except ParseError:
                continue
        copies: dict[str, ParsedRule] = {}
        if parsed is not None and parsed.is_copy:
            existing = self._row(parsed.id)
            approved = self._approved(self._versions(existing)) if existing else []
            if approved:
                try:
                    copies[parsed.id] = parse_rule(
                        approved[-1].expression["markdown"], self.catalog
                    )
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
        if not ID_PATTERN.match(parsed.id):
            raise ValidationFailed(
                f"The id '{parsed.id}' must use lowercase letters, digits and hyphens only.",
                [
                    {
                        "severity": "error",
                        "category": "syntax",
                        "section": "header",
                        "rule_id": parsed.id,
                        "message": "use only a-z, 0-9 and '-' in the id",
                    }
                ],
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

    # ---------- CRUD ----------

    def create(self, content: str, actor: uuid.UUID) -> RuleSaved:
        parsed = self._parse_or_fail(content)
        if self._row(parsed.id) is not None:
            raise Conflict(
                f"A rule with id '{parsed.id}' already exists. "
                f"Change it with PUT /rules/{parsed.id}."
            )
        author = actor
        rule = m.Rule(
            rule_key=rule_key(parsed.id),
            name=parsed.name,
            kind=CONFIG_KIND[parsed.kind],
            owner_function=parsed.owner or "onboarding",
            description=parsed.one_line(),
            created_by=author,
            updated_by=author,
        )
        self.s.add(rule)
        self.s.flush()  # gives the rule its uid
        self.s.add(
            m.RuleVersion(
                rule_uid=rule.uid,
                version_no=1,
                status="draft",
                created_by=author,
                updated_by=author,
                expression=expression_of(content, parsed, state="draft", author=str(actor)),
            )
        )
        self._audit(parsed.id, "created", actor, name=parsed.name)
        self.s.commit()
        log.info("rule_draft_created", rule_id=parsed.id, user_id=str(actor))
        return RuleSaved(rule=self._out(rule), validation=self.validate(content, parsed.id))

    def list_rules(
        self, page: int, page_size: int, status: str | None = None, q: str | None = None
    ) -> Page[RuleListItem]:
        needle = q.lower() if q else None
        items: list[RuleListItem] = []
        for rule in self.s.scalars(select(m.Rule)):
            item = self._item(rule)
            if status and item.status != status:
                continue
            if needle and not any(
                needle in s.lower() for s in (item.id, item.name, item.description)
            ):
                continue
            items.append(item)
        items.sort(key=lambda i: i.id)
        start = (page - 1) * page_size
        return Page[RuleListItem](
            items=items[start : start + page_size],
            total=len(items),
            page=page,
            page_size=page_size,
        )

    def get(self, rule_id: str) -> RuleOut:
        return self._out(self._get(rule_id))

    def update(self, rule_id: str, content: str, actor: uuid.UUID, note: str = "") -> RuleSaved:
        rule = self._get(rule_id)
        versions = self._versions(rule)
        open_ = self._open(versions)
        previous = self._status(versions)
        if previous == "submitted":
            raise Conflict(
                "This rule is waiting for review and cannot be edited. "
                "A reviewer must reject it (send it back) first."
            )
        if open_ is not None:
            self._require_author(open_, actor)
        parsed = self._parse_or_fail(content, expected_id=rule_id)
        author = actor
        if open_ is None:  # a new revision of an approved rule
            open_ = m.RuleVersion(
                rule_uid=rule.uid,
                version_no=versions[-1].version_no + 1,
                status="draft",
                created_by=author,
                updated_by=author,
                expression={},
            )
            self.s.add(open_)
            draft_author, review_comment = str(actor), ""
        else:
            draft_author = open_.expression["author"]
            review_comment = open_.expression.get("review_comment", "")
            open_.updated_by = author
        open_.expression = expression_of(
            content,
            parsed,
            state="draft",
            author=draft_author,
            review_comment=review_comment,
        )
        rule.name, rule.description = parsed.name, parsed.one_line()
        rule.kind, rule.updated_by = CONFIG_KIND[parsed.kind], author
        self._audit(rule_id, "draft_updated", actor, note=note, previous_status=previous)
        self.s.commit()
        log.info("rule_draft_updated", rule_id=rule_id, user_id=str(actor), previous=previous)
        return RuleSaved(rule=self._out(rule), validation=self.validate(content, rule_id))

    def delete(self, rule_id: str, actor: uuid.UUID) -> DeleteResult:
        rule = self._get(rule_id)
        versions = self._versions(rule)
        open_ = self._open(versions)
        if self._status(versions) == "submitted":
            raise Conflict("This rule is waiting for review. Ask a reviewer to reject it first.")
        if open_ is None:
            raise Conflict("Only drafts can be deleted. Approved versions are permanent.")
        self._require_author(open_, actor)
        approved = self._approved(versions)
        if approved:  # discard the revision, go back to the approved text
            last = approved[-1]
            parsed = parse_rule(last.expression["markdown"], self.catalog)
            self.s.delete(open_)
            rule.name, rule.description = parsed.name, parsed.one_line()
            rule.kind, rule.updated_by = CONFIG_KIND[parsed.kind], actor
            self._audit(rule_id, "draft_discarded", actor, back_to_version=last.version_no)
            self.s.commit()
            log.info("rule_draft_discarded", rule_id=rule_id, user_id=str(actor))
            return DeleteResult(id=rule_id, result="draft_discarded", status="approved")
        self._audit(rule_id, "draft_deleted", actor)
        self.s.delete(open_)
        self.s.flush()
        self.s.delete(rule)
        self.s.commit()
        log.info("rule_draft_deleted", rule_id=rule_id, user_id=str(actor))
        return DeleteResult(id=rule_id, result="deleted")

    # ---------- workflow ----------

    def submit(self, rule_id: str, actor: uuid.UUID, reason: str) -> RuleOut:
        rule = self._get(rule_id)
        versions = self._versions(rule)
        open_ = self._open(versions)
        status = self._status(versions)
        if open_ is None or status != "draft":
            raise Conflict(
                f"Only a draft can be submitted. This rule is '{status}'."
                + (" Edit it first." if status == "rejected" else "")
            )
        self._require_author(open_, actor)
        result = self.validate(open_.expression["markdown"], rule_id)
        if not result.valid:
            raise ValidationFailed(
                "Fix these errors before submitting for approval.",
                [e.model_dump() for e in result.errors],
            )
        open_.status = "in_review"
        open_.expression = {
            **open_.expression,
            "state": "submitted",
            "submit_reason": reason,
            "review_comment": "",
        }
        open_.updated_by = actor
        self._audit(rule_id, "submitted", actor, reason=reason, warnings=len(result.warnings))
        self.s.commit()
        log.info("rule_submitted", rule_id=rule_id, user_id=str(actor))
        return self._out(rule)

    def _reviewable(self, rule_id: str, actor: uuid.UUID) -> tuple[m.Rule, m.RuleVersion]:
        rule = self._get(rule_id)
        versions = self._versions(rule)
        open_ = self._open(versions)
        status = self._status(versions)
        if open_ is None or status != "submitted":
            raise Conflict(f"Only a submitted rule can be reviewed. This rule is '{status}'.")
        # Separation of duties: user uids, never names. created_by is the account that opened the
        # change, expression["author"] the one that wrote the draft (the same unless it was edited).
        if open_.created_by == actor or open_.expression["author"] == str(actor):
            log.warning("review_refused", reason="own_change", rule_id=rule_id, user_id=str(actor))
            raise Forbidden("You cannot review your own change. Another reviewer must do it.")
        return rule, open_

    def approve(
        self, rule_id: str, actor: uuid.UUID, effective_date: date, comment: str = ""
    ) -> RuleOut:
        rule, open_ = self._reviewable(rule_id, actor)
        result = self.validate(open_.expression["markdown"], rule_id)  # checks run again
        if not result.valid:
            raise ValidationFailed(
                "The rule no longer passes the checks, so it cannot be approved.",
                [e.model_dump() for e in result.errors],
            )
        approver = actor
        parsed = parse_rule(open_.expression["markdown"], self.catalog)
        new_parsed = replace(parsed, version=open_.version_no, effective=effective_date.isoformat())
        text = write_rule(new_parsed)
        open_.expression = {
            **open_.expression,
            "markdown": text,
            "parsed": parsed_summary(new_parsed),
            "state": "approved",
            "effective_date": effective_date.isoformat(),
            "approver": str(actor),
            "comment": comment,
        }
        open_.status = "approved"
        open_.approved_by = approver
        open_.approved_at = datetime.now(UTC)
        open_.updated_by = approver
        rule.name, rule.description = new_parsed.name, new_parsed.one_line()
        rule.kind, rule.updated_by = CONFIG_KIND[new_parsed.kind], approver
        self._audit(
            rule_id,
            "approved",
            actor,
            version=open_.version_no,
            author=open_.expression["author"],
            effective_date=effective_date.isoformat(),
            comment=comment,
        )
        self.s.commit()
        log.info("rule_approved", rule_id=rule_id, version=open_.version_no, user_id=str(actor))
        return self._out(rule)

    def reject(self, rule_id: str, actor: uuid.UUID, reason: str) -> RuleOut:
        rule, open_ = self._reviewable(rule_id, actor)
        open_.status = "draft"
        open_.expression = {**open_.expression, "state": "rejected", "review_comment": reason}
        open_.updated_by = actor
        self._audit(rule_id, "rejected", actor, reason=reason, author=open_.expression["author"])
        self.s.commit()
        log.info("rule_rejected", rule_id=rule_id, user_id=str(actor))
        return self._out(rule)

    # ---------- history ----------

    def versions(self, rule_id: str) -> list[VersionOut]:
        rule = self._get(rule_id)
        return [
            VersionOut(
                version_num=v.version_no,
                effective_date=date.fromisoformat(v.expression["effective_date"]),
                content=v.expression["markdown"],
                created_by=v.expression["author"],
                approved_by=v.expression["approver"],
                comment=v.expression["comment"],
                created_at=v.created_at,
            )
            for v in reversed(self._approved(self._versions(rule)))
        ]

    def audit(self, rule_id: str, limit: int = 200, offset: int = 0) -> list[AuditOut]:
        rows = self.s.scalars(
            select(m.ConfigChangeLog)
            .where(m.ConfigChangeLog.row_uid == audit_row_uid(rule_key(rule_id)))
            .order_by(m.ConfigChangeLog.created_at, m.ConfigChangeLog.uid)
            .offset(offset)
            .limit(limit)
        ).all()
        if not rows and self._row(rule_id) is None:
            raise NotFound(f"Rule '{rule_id}' has no history")
        out: list[AuditOut] = []
        for r in rows:
            values = dict(r.new_values or {})
            out.append(
                AuditOut(
                    id=str(r.uid),
                    action=values.get("poc_action", r.action),
                    actor=values.get("actor", ""),
                    timestamp=r.created_at,
                    details={
                        k: v
                        for k, v in values.items()
                        if k not in ("poc_action", "actor", "rule_key")
                    },
                )
            )
        return out


def count_rules(session: Session) -> int:
    return int(session.scalar(select(func.count()).select_from(m.Rule)) or 0)
