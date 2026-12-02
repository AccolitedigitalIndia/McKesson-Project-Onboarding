"""Rule CRUD, status workflow, versions and audit trail."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from ..deps import Actor, get_actor, get_service, require_reviewer
from ..schemas import (
    ApproveRequest,
    AuditOut,
    DeleteResult,
    Page,
    RejectRequest,
    RuleCreate,
    RuleListItem,
    RuleOut,
    RuleSaved,
    RuleUpdate,
    SubmitRequest,
    VersionOut,
)
from ..service import RuleService

router = APIRouter(prefix="/rules", tags=["rules"])
Svc = Annotated[RuleService, Depends(get_service)]
Author = Annotated[Actor, Depends(get_actor)]
Reviewer = Annotated[Actor, Depends(require_reviewer)]


# ---- CRUD ----


@router.post("", response_model=RuleSaved, status_code=201, summary="Create a draft rule")
def create_rule(body: RuleCreate, svc: Svc, actor: Author) -> RuleSaved:
    return svc.create(body.content, actor)


@router.get("", response_model=Page[RuleListItem], summary="List rules (paginated)")
def list_rules(
    svc: Svc,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    status: Annotated[str | None, Query(pattern="^(draft|submitted|approved|rejected)$")] = None,
    q: Annotated[str | None, Query(description="Search id, name and description")] = None,
) -> Page[RuleListItem]:
    return svc.list_rules(page, page_size, status, q)


@router.get("/{rule_id}", response_model=RuleOut, summary="Fetch a rule")
def get_rule(rule_id: str, svc: Svc) -> RuleOut:
    return svc.get(rule_id)


@router.put("/{rule_id}", response_model=RuleSaved, summary="Update the draft")
def update_rule(rule_id: str, body: RuleUpdate, svc: Svc, actor: Author) -> RuleSaved:
    return svc.update(rule_id, body.content, actor, body.note)


@router.delete("/{rule_id}", response_model=DeleteResult, summary="Delete a draft")
def delete_rule(rule_id: str, svc: Svc, actor: Author) -> DeleteResult:
    return svc.delete(rule_id, actor)


# ---- workflow: draft -> submitted -> approved | rejected ----


@router.post("/{rule_id}/submit", response_model=RuleOut, summary="Submit for approval")
def submit_rule(rule_id: str, body: SubmitRequest, svc: Svc, actor: Author) -> RuleOut:
    return svc.submit(rule_id, actor, body.reason)


@router.post(
    "/{rule_id}/approve",
    response_model=RuleOut,
    summary="Approve (reviewer): the draft becomes an immutable approved version",
)
def approve_rule(rule_id: str, body: ApproveRequest, svc: Svc, actor: Reviewer) -> RuleOut:
    return svc.approve(rule_id, actor, body.effective_date, body.comment)


@router.post("/{rule_id}/reject", response_model=RuleOut, summary="Reject with a reason (reviewer)")
def reject_rule(rule_id: str, body: RejectRequest, svc: Svc, actor: Reviewer) -> RuleOut:
    return svc.reject(rule_id, actor, body.reason)


@router.post(
    "/{rule_id}/publish", response_model=RuleOut, summary="Publish an approved version (reviewer)"
)
def publish_rule(rule_id: str, svc: Svc, actor: Reviewer) -> RuleOut:
    return svc.publish(rule_id, actor)


# ---- history ----


@router.get(
    "/{rule_id}/versions",
    response_model=list[VersionOut],
    summary="Approved versions, newest first",
)
def rule_versions(rule_id: str, svc: Svc) -> list[VersionOut]:
    return svc.versions(rule_id)


@router.get("/{rule_id}/audit", response_model=list[AuditOut], summary="Audit trail, oldest first")
def rule_audit(
    rule_id: str,
    svc: Svc,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[AuditOut]:
    return svc.audit(rule_id, limit, offset)
