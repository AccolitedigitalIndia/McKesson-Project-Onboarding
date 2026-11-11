"""Decision API: evaluate a rule against case facts, and read the decision log.

Evaluation never writes anywhere but this service's own `decision_log`; rules and the
catalog are only read. Callers (later: Temporal's `evaluate_rule` Activity) identify
themselves with the placeholder `X-Actor` header, as the rule API does today.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Header, Query, Request

from app.db.models import DecisionLog
from app.db.session import SessionDep
from app.errors import DecisionNotFound
from app.repositories import decisions
from app.schemas.decision import DecisionOut, DecisionRecord, EvaluateRequest
from app.service import DecisionService, to_out

router = APIRouter(tags=["decisions"])


def _record(row: DecisionLog) -> DecisionRecord:
    return DecisionRecord(
        **to_out(row).model_dump(),
        case_id=row.case_id,
        inputs=row.inputs,
        effective_inputs=row.effective_inputs,
        requested_by=row.requested_by,
    )


@router.post(
    "/evaluate",
    response_model=DecisionOut,
    summary="Evaluate a rule against case facts and log the decision",
    responses={
        404: {"description": "Unknown rule, or no approved version in effect on the date"},
        422: {"description": "Facts not in the catalog, or the rule version cannot be evaluated"},
        503: {"description": "onboard-rules or the fact catalog is not reachable"},
    },
)
async def evaluate(
    body: EvaluateRequest,
    request: Request,
    session: SessionDep,
    x_actor: Annotated[str | None, Header()] = None,
) -> DecisionOut:
    service: DecisionService = request.app.state.decision_service
    return await service.evaluate(session, body, x_actor or "anonymous")


@router.get(
    "/decisions/{decision_id}", response_model=DecisionRecord, summary="One logged decision"
)
async def get_decision(decision_id: uuid.UUID, session: SessionDep) -> DecisionRecord:
    row = await decisions.get(session, decision_id)
    if row is None:
        raise DecisionNotFound(f"Decision {decision_id} does not exist.")
    return _record(row)


@router.get(
    "/decisions", response_model=list[DecisionRecord], summary="Logged decisions, newest first"
)
async def list_decisions(
    session: SessionDep,
    rule_id: str | None = None,
    case_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[DecisionRecord]:
    rows = await decisions.list_decisions(
        session, rule_id=rule_id, case_id=case_id, limit=limit, offset=offset
    )
    return [_record(r) for r in rows]
