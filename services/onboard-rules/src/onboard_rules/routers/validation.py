"""Validation endpoints. Read-only: nothing is saved. Registered before /rules/{id}."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from ..deps import get_service
from ..schemas import ValidateRequest, ValidationResult
from ..service import RuleService

router = APIRouter(prefix="/rules/validate", tags=["validation"])
Svc = Annotated[RuleService, Depends(get_service)]


@router.post("", response_model=ValidationResult, summary="Full validation (all checks)")
def validate_full(body: ValidateRequest, svc: Svc) -> ValidationResult:
    return svc.validate(body.content, body.rule_id)


@router.post(
    "/syntax",
    response_model=ValidationResult,
    summary="Format check: the file reads and every value fits its type",
)
def validate_syntax(body: ValidateRequest, svc: Svc) -> ValidationResult:
    return svc.validate(body.content, body.rule_id, ("syntax",))


@router.post(
    "/conflicts",
    response_model=ValidationResult,
    summary="Overlap detection: contradicting examples, overlap with other rules",
)
def validate_conflicts(body: ValidateRequest, svc: Svc) -> ValidationResult:
    return svc.validate(body.content, body.rule_id, ("conflicts",))


@router.post(
    "/completeness",
    response_model=ValidationResult,
    summary="Missing facts, outcomes and lists; undeclared or unused data",
)
def validate_completeness(body: ValidateRequest, svc: Svc) -> ValidationResult:
    return svc.validate(body.content, body.rule_id, ("completeness",))


@router.post(
    "/quality",
    response_model=ValidationResult,
    summary="Edge cases: boundary examples, uncovered outcomes, missing fallback",
)
def validate_quality(body: ValidateRequest, svc: Svc) -> ValidationResult:
    return svc.validate(body.content, body.rule_id, ("quality",))
