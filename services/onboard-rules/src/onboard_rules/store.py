"""How a rule is stored in the config schema: the mapping between rule files and config rows.

The rules live in ``config.rule`` (one row per rule) and ``config.rule_version`` (one row per
version), written by migrations in packages/python/db-migrations. Everything here is a pure
function, so the mapping can be tested without a database.

* kind: the rule file's kind is kept in the expression; the config kind is one of
  decision / condition / calculation (``config.rule.kind``).
* status: the editor's status (draft, submitted, approved, rejected) is derived from the rule's
  open version (in_review or draft) and its latest approved or published version.
* expression (jsonb): the rule file's markdown plus the editor's workflow fields. Keys:
  markdown, kind, effective_date, submit_reason, review_comment, rejected, approval_comment.
"""

from __future__ import annotations

from typing import Any

from mckesson_db.models import ConfigChangeLog, ConfigRuleVersion
from mckesson_db.models.config_rules import EXPRESSION_LANGUAGE_MARKDOWN
from mckesson_db.workflow_constants import ChangeKind, VersionStatus

OPEN_STATUSES = (VersionStatus.DRAFT, VersionStatus.IN_REVIEW)
LIVE_STATUSES = (VersionStatus.APPROVED, VersionStatus.PUBLISHED)

# Rule-file kind -> config.rule.kind. A "list" is a value list, not a decision: it is stored as a
# calculation because a calculation is the closest of the three config kinds.
CONFIG_KIND = {
    "decision rule": "decision",
    "data validation": "condition",
    "data requirement": "condition",
    "list": "calculation",
}

# Editor event -> (config_change_log.action, table it is about). The event name itself is kept in
# new_values["event"], so the audit view can still show the editor's own wording.
EVENT_ACTION: dict[str, tuple[ChangeKind, str]] = {
    "created": (ChangeKind.INSERT, "config.rule"),
    "seeded": (ChangeKind.SEED, "config.rule"),
    "draft_updated": (ChangeKind.UPDATE, "config.rule_version"),
    "draft_discarded": (ChangeKind.DELETE, "config.rule_version"),
    "draft_deleted": (ChangeKind.DELETE, "config.rule"),
    "submitted": (ChangeKind.SUBMIT, "config.rule_version"),
    "approved": (ChangeKind.APPROVE, "config.rule_version"),
    "rejected": (ChangeKind.REJECT, "config.rule_version"),
    "published": (ChangeKind.PUBLISH, "config.rule_version"),
}


def config_kind(file_kind: str) -> str:
    try:
        return CONFIG_KIND[file_kind]
    except KeyError as exc:
        raise ValueError(f"no config kind for rule kind '{file_kind}'") from exc


def new_expression(markdown: str, file_kind: str, **fields: Any) -> dict[str, Any]:
    """The expression of a version. Unset workflow fields are empty, not missing."""
    expression: dict[str, Any] = {
        "markdown": markdown,
        "kind": file_kind,
        "effective_date": None,
        "submit_reason": "",
        "review_comment": "",
        "rejected": False,
        "approval_comment": "",
    }
    unknown = set(fields) - set(expression)
    if unknown:
        raise ValueError(f"unknown expression fields: {sorted(unknown)}")
    expression.update(fields)
    return expression


def version_row(
    expression: dict[str, Any], version_no: int, status: VersionStatus, actor_uid: Any
) -> ConfigRuleVersion:
    return ConfigRuleVersion(
        version_no=version_no,
        expression=expression,
        expression_language=EXPRESSION_LANGUAGE_MARKDOWN,
        status=status,
        created_by=actor_uid,
        updated_by=actor_uid,
    )


def open_version(versions: list[ConfigRuleVersion]) -> ConfigRuleVersion | None:
    """The one draft or submitted version (the database allows at most one)."""
    for version in versions:
        if version.status in OPEN_STATUSES:
            return version
    return None


def current_version(versions: list[ConfigRuleVersion]) -> ConfigRuleVersion | None:
    """The newest approved or published version: the live text of the rule."""
    live = [v for v in versions if v.status in LIVE_STATUSES]
    return max(live, key=lambda v: v.version_no) if live else None


def latest_version_no(versions: list[ConfigRuleVersion]) -> int:
    return max((v.version_no for v in versions), default=0)


def rule_status(versions: list[ConfigRuleVersion]) -> str:
    """The editor's status: draft | submitted | approved | rejected."""
    open_ = open_version(versions)
    if open_ is not None:
        if open_.status == VersionStatus.IN_REVIEW:
            return "submitted"
        if open_.expression.get("rejected"):
            return "rejected"
        return "draft"
    return "approved" if current_version(versions) is not None else "draft"


def shown_version(versions: list[ConfigRuleVersion]) -> ConfigRuleVersion | None:
    """The version whose text the editor shows: the open one, else the live one."""
    return open_version(versions) or current_version(versions)


def audit_row(
    actor_uid: Any,
    event: str,
    rule_key: str,
    row_uid: Any,
    reason: str | None = None,
    **details: Any,
) -> ConfigChangeLog:
    action, table = EVENT_ACTION[event]
    return ConfigChangeLog(
        created_by=actor_uid,
        table_name=table,
        row_uid=row_uid,
        action=action,
        new_values={"event": event, "rule_key": rule_key, **details},
        reason=reason or None,
    )
