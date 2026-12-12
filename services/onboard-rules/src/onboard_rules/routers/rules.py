"""Rule CRUD, status workflow, versions and audit trail."""

from __future__ import annotations

from typing import Annotated

from authz_core import trusted_service_for
from fastapi import APIRouter, Depends, Query

from ..callers import BFF_INTERNAL, CALLERS
from ..deps import Actor, get_service, needs_any
from ..permissions import AUTHOR, REVIEW, VIEW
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
Author = Annotated[Actor, Depends(needs_any(*AUTHOR))]
Reviewer = Annotated[Actor, Depends(needs_any(*REVIEW))]
Viewer = Annotated[Actor, Depends(needs_any(*VIEW))]


# ---- CRUD ----


@router.post("", response_model=RuleSaved, status_code=201, summary="Create a draft rule")
@trusted_service_for(*CALLERS)
def create_rule(body: RuleCreate, svc: Svc, actor: Author) -> RuleSaved:
    return svc.create(body.content, actor.uid)


@router.get("", response_model=Page[RuleListItem], summary="List rules (paginated)")
@trusted_service_for(*CALLERS)
def list_rules(
    svc: Svc,
    _: Viewer,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    status: Annotated[str | None, Query(pattern="^(draft|submitted|approved|rejected)$")] = None,
    q: Annotated[str | None, Query(description="Search id, name and description")] = None,
) -> Page[RuleListItem]:
    return svc.list_rules(page, page_size, status, q)


@router.get("/{rule_id}", response_model=RuleOut, summary="Fetch a rule")
@trusted_service_for(*CALLERS)
def get_rule(rule_id: str, svc: Svc, _: Viewer) -> RuleOut:
    return svc.get(rule_id)


@router.put("/{rule_id}", response_model=RuleSaved, summary="Update the draft")
@trusted_service_for(*CALLERS)
def update_rule(rule_id: str, body: RuleUpdate, svc: Svc, actor: Author) -> RuleSaved:
    return svc.update(rule_id, body.content, actor.uid, body.note)


@router.delete("/{rule_id}", response_model=DeleteResult, summary="Delete a draft")
@trusted_service_for(*CALLERS)
def delete_rule(rule_id: str, svc: Svc, actor: Author) -> DeleteResult:
    return svc.delete(rule_id, actor.uid)


# ---- workflow: draft -> submitted -> approved | rejected ----


@router.post("/{rule_id}/submit", response_model=RuleOut, summary="Submit for approval")
@trusted_service_for(*CALLERS)
def submit_rule(rule_id: str, body: SubmitRequest, svc: Svc, actor: Author) -> RuleOut:
    return svc.submit(rule_id, actor.uid, body.reason)


@router.post(
    "/{rule_id}/approve",
    response_model=RuleOut,
    summary="Approve (reviewer): creates the next immutable version",
)
@trusted_service_for(BFF_INTERNAL)  # the MCP server (Claude) can never approve or reject
def approve_rule(rule_id: str, body: ApproveRequest, svc: Svc, actor: Reviewer) -> RuleOut:
    return svc.approve(rule_id, actor.uid, body.effective_date, body.comment)


@router.post("/{rule_id}/reject", response_model=RuleOut, summary="Reject with a reason (reviewer)")
@trusted_service_for(BFF_INTERNAL)  # the MCP server (Claude) can never approve or reject
def reject_rule(rule_id: str, body: RejectRequest, svc: Svc, actor: Reviewer) -> RuleOut:
    return svc.reject(rule_id, actor.uid, body.reason)


# ---- history ----


@router.get(
    "/{rule_id}/versions",
    response_model=list[VersionOut],
    summary="Approved versions, newest first",
)
@trusted_service_for(*CALLERS)
def rule_versions(rule_id: str, svc: Svc, _: Viewer) -> list[VersionOut]:
    return svc.versions(rule_id)


@router.get("/{rule_id}/audit", response_model=list[AuditOut], summary="Audit trail, oldest first")
@trusted_service_for(*CALLERS)
def rule_audit(
    rule_id: str,
    svc: Svc,
    _: Viewer,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[AuditOut]:
    return svc.audit(rule_id, limit, offset)
