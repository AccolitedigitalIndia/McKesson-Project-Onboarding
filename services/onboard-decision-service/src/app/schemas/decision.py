"""Request and response models for the decision API."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class EvaluateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_id: str = Field(min_length=1, description="The rule to run, e.g. 'credit-enhanced-docs'")
    facts: dict[str, Any] = Field(
        description="Case facts by name. Every name must exist in the fact catalog."
    )
    case_id: str | None = Field(
        default=None, max_length=200, description="Caller's case id, stored for traceability"
    )
    as_of_date: date | None = Field(
        default=None,
        description="Pick the version in effect on this date (default: today, UTC). "
        "Use it to replay a past decision.",
    )


class DecisionOut(BaseModel):
    decision_id: uuid.UUID
    rule_id: str
    rule_version: int
    version_effective_date: date
    as_of_date: date
    status: Literal["decided", "no_match", "error"]
    outputs: dict[str, Any]
    matched_steps: list[int]
    flags: list[str]
    detail: str | None = None
    engine: str
    decided_at: datetime


class DecisionRecord(DecisionOut):
    """A logged decision, including the inputs it was made on."""

    case_id: str | None
    inputs: dict[str, Any]
    effective_inputs: dict[str, Any]
    requested_by: str
