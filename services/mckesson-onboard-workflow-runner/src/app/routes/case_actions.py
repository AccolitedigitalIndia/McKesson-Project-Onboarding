"""The one door for what a staff member does to a case: hold, resume, cancel, answer a task.

``POST /cases/{case_id}/actions`` takes an ``action``:

* ``hold``, ``resume`` and ``cancel`` raise ``command_center.onboarding.held``, ``.resumed`` and
  ``.cancelled`` through the same door as every event (``accept_event``): the event records the
  request (a ``case_status`` decision) and the controller applies it, writes the status history and
  the reason. Hold and cancel need a reason code of their scope (``config.reason_code``). Resume
  takes no note (422 ``note_not_allowed``): its event keeps none, so it would be lost.
* ``answer_task`` is ``POST /tasks/{task_id}/approve`` (``approve_task``) for a task of this case.
  A task of a closed case (cancelled or complete, counting a cancel already accepted) is not
  answered: 409 ``case_closed``.

404: no such case, or one the caller may not open (``app.visibility``), the same answer. 403: the
caller lacks the code of the action (``case.hold`` for hold and resume, ``case.cancel`` for cancel,
one of ``ACT`` for a task answer). 409: the case is not in a status the action applies to. The
status checked is the one the case will have once the requests already accepted are applied (a
request waits for the controller): so the second of two clicks is a 409. The case row is locked
for the check, so two clicks at once are taken one after the other. A refused action writes
nothing. After the action is committed the case's workflow is woken. A client that repeats a
status action after losing the response gets a 409, because the action already applied: the
status check under the row lock is what makes the door safe to repeat.
"""

from __future__ import annotations

import json
import time
import uuid
from typing import Annotated, Any, Literal

from audit_core import audited
from audit_core.decorator import REQUEST_PARAMETER
from authz_core import trusted_service_for
from fastapi import APIRouter, Depends, Request
from mckesson_db.access import TenantScope
from mckesson_logging import AccessDenied, get_logger
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from workflow_engine.case_status import ALLOWED, KIND

from app.callers import BFF_INTERNAL
from app.db import get_session
from app.deps import Actor, needs_any, required_scope
from app.errors import ApiError
from app.permissions import ACT, CANCEL, CASE_ACTION, HOLD
from app.repository.intake import IntakeRepository
from app.routes.tasks import ApproveIn, approve_task
from app.runtime.actions import ActionFactory
from app.runtime.intake import accept_event
from app.schemas import EventIn, Subject
from app.temporal.wake import wake_after_commit
from app.visibility import build_viewer, case_visible

log = get_logger(__name__)
router = APIRouter(tags=["case-actions"])
Session = Annotated[AsyncSession, Depends(get_session)]
Scope = Annotated[TenantScope, Depends(required_scope)]

Action = Literal["hold", "resume", "cancel", "answer_task"]

# the event each status action raises, and the codes that allow it
EVENT_OF: dict[str, str] = {
    "hold": "command_center.onboarding.held",
    "resume": "command_center.onboarding.resumed",
    "cancel": "command_center.onboarding.cancelled",
}
CODES_OF: dict[str, tuple[str, ...]] = {
    "hold": HOLD,
    "resume": HOLD,
    "cancel": CANCEL,
    "answer_task": ACT,
}
# the reason code scope (``config.reason_code.scope``) an action needs; resume needs none
REASON_SCOPE_OF: dict[str, str] = {"hold": "hold", "cancel": "cancel"}
CLOSED = frozenset({"cancelled", "complete"})
# The bound of the values and identifiers of a task answer (a handful of fields, short texts).
MAX_ANSWER_ENTRIES = 50
MAX_ANSWER_BYTES = 20_000


class CaseActionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: Action
    reason: str | None = Field(default=None, max_length=60)  # reason code key: hold and cancel
    note: str | None = Field(default=None, max_length=1000)
    task_id: uuid.UUID | None = None  # answer_task only
    answer: str | None = Field(default=None, max_length=100)  # an answer key such as ``override``
    values: dict[str, Any] = Field(default_factory=dict)
    identifiers: dict[str, str] = Field(default_factory=dict)
    owner_user_uid: uuid.UUID | None = None

    @field_validator("values", "identifiers")
    @classmethod
    def _bounded(cls, found: dict[str, Any]) -> dict[str, Any]:
        """A task answer carries a handful of fields: cap how many and how much, so a body the BFF
        forwards untouched cannot be made large (the staff are authenticated; this is a bound, not a
        defence)."""
        if len(found) > MAX_ANSWER_ENTRIES:
            raise ValueError(f"at most {MAX_ANSWER_ENTRIES} entries")
        if len(json.dumps(found, default=str)) > MAX_ANSWER_BYTES:
            raise ValueError(f"at most {MAX_ANSWER_BYTES} characters in all")
        return found


class CaseActionOut(BaseModel):
    case_id: uuid.UUID
    action: str
    accepted: bool


def _user_id(person: Actor | None) -> str | None:
    return str(person.uid) if person is not None and person.uid is not None else None


def _refuse(
    status_code: int, code: str, message: str, action: str, case_id: uuid.UUID, person: Actor | None
) -> ApiError:
    log.warning(
        "case_action_refused",
        reason=code,
        action=action,
        case_id=str(case_id),
        user_id=_user_id(person),
    )
    return ApiError(status_code, code, message)


def _check_code(action: str, case_id: uuid.UUID, person: Actor | None) -> None:
    """The caller holds the code of this action. The local Runner (no sign-in) is not held to it,
    as ``needs_any`` lets it in only with ``ENVIRONMENT=local``."""
    if person is None or person.dev:
        return
    if person.permissions.intersection(CODES_OF[action]):
        return
    log.warning(
        "case_action_refused",
        reason="missing_permission",
        action=action,
        case_id=str(case_id),
        user_id=str(person.uid),
        required=sorted(CODES_OF[action]),
    )
    raise AccessDenied(reason="missing_permission", logged=True)


def effective_status(status: str, wanted: str | None) -> str:
    """The status the case will have once its accepted request is applied by the controller (the
    same rule as ``workflow_engine.case_status.plan_status``)."""
    if wanted is not None and wanted != status and (status, wanted) in ALLOWED:
        return wanted
    return status


async def _locked_status(session: AsyncSession, case_id: uuid.UUID) -> str:
    """The case's status, with its row locked until the transaction ends: a second action on the
    same case waits here and then reads what the first one committed."""
    status = (
        await session.execute(
            text("SELECT status FROM runtime.onboarding_case WHERE uid = :c FOR UPDATE"),
            {"c": case_id},
        )
    ).scalar_one()
    wanted = (
        await session.execute(
            text(
                "SELECT outcome FROM runtime.onboarding_case_decision "
                "WHERE onboarding_case_uid = :c AND kind = :k "
                "AND onboarding_case_account_uid IS NULL AND is_current"
            ),
            {"c": case_id, "k": KIND},
        )
    ).scalar_one_or_none()
    return effective_status(str(status), wanted)


def _status_refusal(action: str, status: str) -> tuple[str, str] | None:
    if action == "hold" and status != "active":
        return "case_not_active", f"Only an active case can be held; this one is {status}"
    if action == "resume" and status != "on_hold":
        return "case_not_on_hold", f"Only a case on hold can be resumed; this one is {status}"
    if action == "cancel" and status in CLOSED:
        return "case_closed", f"The case is already {status}"
    return None


async def load_case_for_audit(session: AsyncSession, case_id: uuid.UUID) -> dict[str, Any] | None:
    """The part of a case its audit record keeps: the status it stands at once its accepted request
    is applied (``effective_status``, so a hold or cancel shows at once, not when the workflow
    applies it) and the tenant that owns it. No name, no contact: those may hold personal data."""
    row = (
        (
            await session.execute(
                text(
                    "SELECT c.uid AS case_uid, c.owning_tenant_uid AS tenant_uid, c.status, "
                    "(SELECT d.outcome FROM runtime.onboarding_case_decision d "
                    "WHERE d.onboarding_case_uid = c.uid AND d.kind = :k "
                    "AND d.onboarding_case_account_uid IS NULL AND d.is_current) AS wanted "
                    "FROM runtime.onboarding_case c WHERE c.uid = :c"
                ),
                {"c": case_id, "k": KIND},
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        return None
    return {
        "case_uid": row["case_uid"],
        "tenant_uid": row["tenant_uid"],
        "status": effective_status(str(row["status"]), row["wanted"]),
    }


# A hold, resume or cancel moves the case to another status: that is the record. The answer of a
# task changes the task (``approve_task`` records it) and leaves the case's status as it is, so it
# writes no case record (a record is written only when the value differs).
@router.post("/cases/{case_id}/actions", response_model=CaseActionOut)
@trusted_service_for(BFF_INTERNAL)
@audited(
    entity="case",
    action="status_change",
    load=load_case_for_audit,
    session=get_session,
    entity_uid="case_id",
    case_ref="case_uid",
    tenant_uid="tenant_uid",
)
async def case_action(
    case_id: uuid.UUID,
    body: CaseActionIn,
    request: Request,
    session: Session,
    scope: Scope,
    person: Annotated[Actor | None, Depends(needs_any(*CASE_ACTION))],
) -> CaseActionOut:
    started = time.perf_counter()
    action = body.action
    _check_code(action, case_id, person)
    viewer = await build_viewer(session, person, scope)
    if not await case_visible(session, case_id, viewer):
        raise _refuse(404, "case_not_found", "No such case", action, case_id, person)

    if action == "answer_task":
        await _answer_task(case_id, body, request, session, scope, person)
    else:
        await _change_status(case_id, body, request, session, person)

    await wake_after_commit(request.app.state, case_id)
    log.info(
        "case_action_accepted",
        action=action,
        case_id=str(case_id),
        user_id=_user_id(person),
        duration_ms=round((time.perf_counter() - started) * 1000),
    )
    return CaseActionOut(case_id=case_id, action=action, accepted=True)


async def _change_status(
    case_id: uuid.UUID,
    body: CaseActionIn,
    request: Request,
    session: AsyncSession,
    person: Actor | None,
) -> None:
    action = body.action
    if action == "resume" and body.note is not None:
        message = "A resume takes no note"
        raise _refuse(422, "note_not_allowed", message, action, case_id, person)
    repo = IntakeRepository(session)
    reason_scope = REASON_SCOPE_OF.get(action)
    if reason_scope is not None:
        if not body.reason:
            message = f"This action needs a {reason_scope} reason"
            raise _refuse(422, "reason_required", message, action, case_id, person)
        if not await repo.reason_code_exists(reason_scope, body.reason):
            message = f"No {reason_scope} reason with this key"
            raise _refuse(422, "unknown_reason", message, action, case_id, person)
    refusal = _status_refusal(action, await _locked_status(session, case_id))
    if refusal is not None:
        raise _refuse(409, refusal[0], refusal[1], action, case_id, person)
    note = body.note.strip() if body.note and body.note.strip() else None
    factory: ActionFactory = request.app.state.action_factory
    await accept_event(
        repo,
        EventIn(
            event_type=EVENT_OF[action],
            dedupe_key=f"staff:{action}:{case_id}:{uuid.uuid4()}",
            subject=Subject(onboarding_id=case_id),
            reason=body.reason if reason_scope is not None else None,
            actor=person.name if person is not None and person.name else "local_runner",
            data={"note": note} if note else {},
        ),
        factory,
        commit=False,
        caller_kind="scoped_person",
    )
    await session.commit()  # the request and the lock end together


async def _answer_task(
    case_id: uuid.UUID,
    body: CaseActionIn,
    request: Request,
    session: AsyncSession,
    scope: TenantScope,
    person: Actor | None,
) -> None:
    action = body.action
    if body.task_id is None:
        raise _refuse(422, "task_required", "This action needs a task", action, case_id, person)
    of_case = (
        await session.execute(
            text("SELECT onboarding_case_uid FROM runtime.task WHERE uid = :t"),
            {"t": body.task_id},
        )
    ).scalar_one_or_none()
    if of_case != case_id:
        raise _refuse(
            422, "task_not_of_case", "The task is not one of this case", action, case_id, person
        )
    # the same lock a hold, resume or cancel takes: a cancel accepted just before waits for this
    # answer, or this waits for it and then sees the closed case. approve_task's commit ends it.
    status = await _locked_status(session, case_id)
    if status in CLOSED:
        message = f"The case is {status}: its tasks are not answered"
        raise _refuse(409, "case_closed", message, action, case_id, person)
    try:
        answer = ApproveIn(
            actor=person.name if person is not None and person.name else "local_runner",
            note=body.note if body.note else None,
            identifiers=body.identifiers,
            values=body.values,
            answer=body.answer if body.answer else None,
            owner_user_uid=body.owner_user_uid,
        )
    except ValidationError:
        raise _refuse(
            422, "invalid_answer", "The answer is not valid", action, case_id, person
        ) from None
    try:
        # the same work as POST /tasks/{id}/approve; it commits its own write. The route is
        # @audited: the decorator takes the request under its own name, and the task's record is
        # written as it is when the route is called over HTTP.
        await approve_task(
            task_id=body.task_id,
            body=answer,
            session=session,
            scope=scope,
            person=person,
            **{REQUEST_PARAMETER: request},
        )
    except ApiError as exc:
        log.warning(
            "case_action_refused",
            reason=exc.code,
            action=action,
            case_id=str(case_id),
            task_id=str(body.task_id),
            user_id=_user_id(person),
        )
        raise
