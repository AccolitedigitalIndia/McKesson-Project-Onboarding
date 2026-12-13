"""Request and response models (the service contract)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")

# Size limits on what a caller may send (a rule file is a few KB; these are generous ceilings).
MAX_CONTENT = 200_000
MAX_TEXT = 4_000


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int


# ---- validation ----


class IssueOut(BaseModel):
    severity: str = Field(description="error | warning")
    category: str = Field(description="syntax | completeness | conflicts | quality")
    message: str
    section: str = "header"
    rule_id: str = ""


class ValidationResult(BaseModel):
    valid: bool = Field(description="true when there are no errors (warnings are allowed)")
    errors: list[IssueOut]
    warnings: list[IssueOut]
    checks_run: list[str]


class ValidateRequest(BaseModel):
    content: str = Field(
        max_length=MAX_CONTENT, description="The whole rule file (markdown with a header)"
    )
    rule_id: str | None = Field(
        default=None,
        max_length=200,
        description="Existing rule being edited; leave out for a new rule",
    )


# ---- rules ----


class RuleCreate(BaseModel):
    content: str = Field(
        max_length=MAX_CONTENT, description="The whole rule file. Its header id/name name the rule."
    )


class RuleUpdate(BaseModel):
    content: str = Field(max_length=MAX_CONTENT)
    note: str = Field(
        default="",
        max_length=MAX_TEXT,
        description="What was asked for / why, kept in the audit trail",
    )


class RuleListItem(BaseModel):
    id: str
    name: str
    description: str
    kind: str
    status: str
    current_version: int | None
    updated_at: datetime
    draft_author: str | None = Field(default=None, description="Who is writing the open draft")


class RuleOut(RuleListItem):
    content: str
    created_by: str
    created_at: datetime
    has_draft: bool
    review_comment: str = Field(default="", description="Latest rejection reason, if any")


class RuleSaved(BaseModel):
    rule: RuleOut
    validation: ValidationResult


class DeleteResult(BaseModel):
    id: str
    result: str = Field(description="deleted (rule removed) | draft_discarded (back to approved)")
    status: str | None = None


# ---- workflow ----


class SubmitRequest(BaseModel):
    reason: str = Field(
        min_length=1, max_length=MAX_TEXT, description="The author's reason for the change"
    )


class ApproveRequest(BaseModel):
    effective_date: date
    comment: str = Field(default="", max_length=MAX_TEXT)


class RejectRequest(BaseModel):
    reason: str = Field(min_length=1, max_length=MAX_TEXT)


class VersionOut(BaseModel):
    version_num: int
    effective_date: date
    content: str
    created_by: str
    approved_by: str
    comment: str
    created_at: datetime


class AuditOut(BaseModel):
    id: str = Field(description="uid of the config.config_change_log row")
    action: str
    actor: str
    timestamp: datetime
    details: dict[str, Any]


class HealthOut(BaseModel):
    status: str
    version: str
    database: str
