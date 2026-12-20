"""Tasks: the work items people do, in ``runtime.task``.

A task is created from a ``create_task`` outbox row (by the executor's ``CreateTaskSender``),
completed by a person (``complete``), and listed for the people it is for. A task has no queue:
it says who it is for (``for_role`` and ``for_user_type``) and how urgent it is (``priority``); the
list a person sees is the tasks addressed to them or to their roles. No function
logs a title, a context or a note: they hold personal data (ADR-0005).
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from mckesson_db.access import TenantScope
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from workflow_engine.documents import ROLE_REQUEST, USER_TYPE_REQUEST

from app.config_client import StepInfo
from app.config_client import current as current_catalog
from app.repository.intake import SYSTEM

OPEN_STATUSES = ("open", "in_progress")


@dataclass(frozen=True)
class TaskRow:
    uid: uuid.UUID
    tenant_uid: uuid.UUID
    onboarding_case_uid: uuid.UUID
    opportunity_id: str
    step_code: str | None
    title: str
    context: dict[str, Any]
    status: str
    priority: int
    due_at: datetime | None
    completion_event_type: str | None
    outcome: str | None
    completed_by: str | None
    completed_at: datetime | None
    created_at: datetime
    completion_event_status: str | None = None
    completion_event_data: dict[str, Any] | None = None
    # The outbox row that made the task (an adapter call, for a task that stands in for an outside
    # system: see ``HumanTask`` in adapters/base.py). None for a task made some other way.
    outbox_action_uid: uuid.UUID | None = None
    # The internal tenant that owns the case (ADR-0008): who may see the task.
    owning_tenant_uid: uuid.UUID | None = None
    # Who the task is for, when its action said so: a role key and "internal" or "external".
    for_role: str | None = None
    for_user_type: str | None = None
    # The choices the task is completed with, when its action named them (retry, ignore ...).
    answers: list[dict[str, Any]] | None = None


_SELECT = (
    "SELECT t.uid, t.tenant_uid, t.onboarding_case_uid, c.opportunity_id, i.workflow_step_uid, "
    "t.title, t.context, t.status, t.priority, t.due_at, t.completion_event_type, t.outcome, "
    "t.completed_by, t.completed_at, t.created_at, t.completion_event_status, "
    "t.completion_event_data, t.outbox_action_uid, c.owning_tenant_uid, t.for_role, "
    "t.for_user_type, t.answers FROM runtime.task t "
    "JOIN runtime.onboarding_case c ON c.uid = t.onboarding_case_uid "
    "LEFT JOIN runtime.workflow_step_instance i ON i.uid = t.workflow_step_instance_uid "
)


_SELECT_STEP = (
    "SELECT i.workflow_step_uid FROM runtime.task t "
    "LEFT JOIN runtime.workflow_step_instance i ON i.uid = t.workflow_step_instance_uid "
)


async def _codes(rows: list[Any], known: dict[uuid.UUID, StepInfo] | None = None) -> list[TaskRow]:
    """The task rows, each with its step's code (the step is the configurator-service's). ``known``:
    the steps already asked for (a caller that holds a row lock asks BEFORE it takes the lock)."""
    steps = (
        known
        if known is not None
        else await current_catalog().steps({r[4] for r in rows if r[4] is not None})
    )
    return [_row(r, steps[r[4]].code if r[4] in steps else None) for r in rows]


def _row(r: Any, step_code: str | None) -> TaskRow:
    context = json.loads(r[6]) if isinstance(r[6], str) else r[6]
    return TaskRow(
        uid=r[0],
        tenant_uid=r[1],
        onboarding_case_uid=r[2],
        opportunity_id=r[3],
        step_code=step_code,
        title=r[5],
        context=context,
        status=r[7],
        priority=r[8],
        due_at=r[9],
        completion_event_type=r[10],
        outcome=r[11],
        completed_by=r[12],
        completed_at=r[13],
        created_at=r[14],
        completion_event_status=r[15],
        completion_event_data=json.loads(r[16]) if isinstance(r[16], str) else r[16],
        outbox_action_uid=r[17],
        owning_tenant_uid=r[18],
        for_role=r[19],
        for_user_type=r[20],
        answers=json.loads(r[21]) if isinstance(r[21], str) else r[21],
    )


class TaskRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self,
        case_uid: uuid.UUID,
        title: str,
        *,
        role: str,
        user_type: str,
        priority: int = 1,
        context: dict[str, Any] | None = None,
        step_instance_uid: uuid.UUID | None = None,
        outbox_action_uid: uuid.UUID | None = None,
        completion_event_type: str | None = None,
        completion_event_status: str | None = None,
        completion_event_data: dict[str, Any] | None = None,
        due_at: datetime | None = None,
        answers: list[dict[str, Any]] | None = None,
    ) -> uuid.UUID:
        """A task for an onboarding, addressed to a role and a kind of user (``internal`` or
        ``external``), with a priority (higher is more urgent). The tenant is the onboarding's.
        Raises ``LookupError`` if the onboarding does not exist."""
        row = (
            await self.session.execute(
                text("SELECT tenant_uid FROM runtime.onboarding_case WHERE uid = :c"),
                {"c": case_uid},
            )
        ).first()
        if row is None:
            raise LookupError("no such onboarding")
        created = await self.session.execute(
            text(
                "INSERT INTO runtime.task (created_by, updated_by, tenant_uid, "
                "onboarding_case_uid, workflow_step_instance_uid, outbox_action_uid, "
                "title, context, completion_event_type, completion_event_status, "
                "completion_event_data, priority, due_at, for_role, for_user_type, answers) "
                "VALUES (:sys, :sys, :t, :c, :i, :o, "
                ":title, CAST(:ctx AS jsonb), :ev, :evs, CAST(:evd AS jsonb), :p, :due, "
                ":role, :utype, CAST(:answers AS jsonb)) "
                "RETURNING uid"
            ),
            {
                "sys": SYSTEM,
                "t": row[0],
                "c": case_uid,
                "i": step_instance_uid,
                "o": outbox_action_uid,
                "title": title,
                "ctx": json.dumps(context or {}, default=str),
                "ev": completion_event_type,
                "evs": completion_event_status,
                "evd": json.dumps(completion_event_data or {}),
                "p": max(int(priority), 1),
                "due": due_at,
                "role": role,
                "utype": user_type,
                "answers": json.dumps(answers) if answers else None,
            },
        )
        uid: uuid.UUID = created.scalar_one()
        return uid

    async def adapter_call_of(self, outbox_uid: uuid.UUID) -> tuple[str, dict[str, Any]] | None:
        """The adapter call (operation key, inputs) an outbox row stands for, or None if the row
        is not a ``call_adapter`` row. How a task that stands in for a system finds its call."""
        row = (
            await self.session.execute(
                text(
                    "SELECT payload FROM runtime.outbox_action "
                    "WHERE uid = :u AND action_type = 'call_adapter'"
                ),
                {"u": outbox_uid},
            )
        ).first()
        if row is None:
            return None
        payload = json.loads(row[0]) if isinstance(row[0], str) else row[0]
        operation = payload.get("operation")
        if not isinstance(operation, str):
            return None
        return operation, dict(payload.get("inputs") or {})

    async def for_outbox(self, outbox_uid: uuid.UUID) -> uuid.UUID | None:
        """The task an outbox row already made, or None (so a retried send makes no second one)."""
        found = (
            await self.session.execute(
                text("SELECT uid FROM runtime.task WHERE outbox_action_uid = :u"),
                {"u": outbox_uid},
            )
        ).scalar_one_or_none()
        return uuid.UUID(str(found)) if found is not None else None

    async def resolve_for_outbox(self, outbox_uid: uuid.UUID, note: str) -> int:
        """Close the open task an outbox row made, because the row has since succeeded (a replay
        of a dead-lettered action). Returns how many were closed (0 or 1)."""
        result = await self.session.execute(
            text(
                "UPDATE runtime.task SET status = 'done', outcome = 'resolved', "
                "completed_by = 'system', completed_at = now(), completion_note = :n, "
                "updated_by = :sys WHERE outbox_action_uid = :u "
                "AND status IN ('open', 'in_progress')"
            ),
            {"n": note, "sys": SYSTEM, "u": outbox_uid},
        )
        return int(result.rowcount)  # type: ignore[attr-defined]

    async def link_to_step(self, step_instance_uid: uuid.UUID, task_uid: uuid.UUID) -> None:
        """Make the task the step instance's ``task_ref``."""
        await self.session.execute(
            text(
                "UPDATE runtime.workflow_step_instance SET task_ref = :ref, updated_by = :sys "
                "WHERE uid = :i"
            ),
            {"ref": str(task_uid), "sys": SYSTEM, "i": step_instance_uid},
        )

    async def get(self, task_uid: uuid.UUID, *, lock: bool = False) -> TaskRow | None:
        """One task. ``lock`` holds its row until the transaction ends (to complete it).

        The step's name is the configurator-service's. With ``lock`` it is asked for BEFORE the row
        is locked (the step of a task never changes), so no call to another service is made while
        the lock is held."""
        known: dict[uuid.UUID, StepInfo] | None = None
        if lock:
            step_uid = (
                await self.session.execute(
                    text(
                        _SELECT_STEP + "WHERE t.uid = :u",
                    ),
                    {"u": task_uid},
                )
            ).scalar_one_or_none()
            known = await current_catalog().steps({step_uid}) if step_uid is not None else {}
        sql = _SELECT + "WHERE t.uid = :u" + (" FOR UPDATE OF t" if lock else "")
        row = (await self.session.execute(text(sql), {"u": task_uid})).first()
        return (await _codes([row], known))[0] if row else None

    async def find(
        self,
        case_uid: uuid.UUID | None,
        status: str | None,
        scope: TenantScope,
        limit: int = 100,
    ) -> list[TaskRow]:
        """Tasks of the cases ``scope`` may see. The scope is required: an empty one finds nothing
        (it is never read as "no filter")."""
        where: list[str] = []
        params: dict[str, Any] = {"n": limit}
        if not scope.everything:
            where.append("c.owning_tenant_uid = ANY(CAST(:own AS uuid[]))")
            params["own"] = sorted(scope.tenant_uids)
        if case_uid is not None:
            where.append("t.onboarding_case_uid = :c")
            params["c"] = case_uid
        if status == "open":
            where.append("t.status IN ('open', 'in_progress')")
        elif status is not None:
            where.append("t.status = :s")
            params["s"] = status
        clause = ("WHERE " + " AND ".join(where) + " ") if where else ""
        rows = await self.session.execute(
            text(_SELECT + clause + "ORDER BY t.priority DESC, t.created_at, t.uid LIMIT :n"),
            params,
        )
        return await _codes(list(rows))

    async def complete_document_requests(
        self, case_uid: uuid.UUID, document_type: str, actor: str
    ) -> int:
        """The open "upload this document" tasks of the onboarding, done: the document came."""
        result = await self.session.execute(
            text(
                "UPDATE runtime.task SET status = 'done', outcome = 'uploaded', "
                "completed_by = :a, completed_at = now(), updated_by = :sys "
                "WHERE onboarding_case_uid = :c AND status IN ('open', 'in_progress') "
                "AND for_role = :role AND for_user_type = :utype "
                "AND context->>'Document type' = :d"
            ),
            {
                "a": actor,
                "sys": SYSTEM,
                "c": case_uid,
                "d": document_type,
                "role": ROLE_REQUEST,
                "utype": USER_TYPE_REQUEST,
            },
        )
        return int(result.rowcount)  # type: ignore[attr-defined]

    async def _step_uid(self, case_uid: uuid.UUID, step_code: str) -> uuid.UUID | None:
        """The uid of the step with this code in the workflow version the onboarding runs."""
        version = (
            await self.session.execute(
                text("SELECT workflow_version_uid FROM runtime.onboarding_case WHERE uid = :c"),
                {"c": case_uid},
            )
        ).scalar_one_or_none()
        if version is None:
            return None
        steps = await current_catalog().steps_of_version(version)
        return next((s.uid for s in steps if s.code == step_code), None)

    async def complete_by_title(self, case_uid: uuid.UUID, step_code: str, title: str) -> int:
        """The open tasks of the onboarding's step with this exact title, done by the engine
        (outcome ``auto``). Only this onboarding's tasks. Returns how many were closed."""
        step_uid = await self._step_uid(case_uid, step_code)
        if step_uid is None:
            return 0
        result = await self.session.execute(
            text(
                "UPDATE runtime.task t SET status = 'done', outcome = 'auto', "
                "completed_by = 'workflow engine', completed_at = now(), updated_by = :sys "
                "FROM runtime.workflow_step_instance i "
                "WHERE i.uid = t.workflow_step_instance_uid AND i.workflow_step_uid = :step "
                "AND t.onboarding_case_uid = :c AND t.title = :title "
                "AND t.status IN ('open', 'in_progress')"
            ),
            {"sys": SYSTEM, "c": case_uid, "step": step_uid, "title": title},
        )
        return int(result.rowcount)  # type: ignore[attr-defined]

    async def cancel_open_for_step(self, case_uid: uuid.UUID, step_code: str) -> int:
        """The open tasks of the onboarding's step, cancelled. Returns how many."""
        step_uid = await self._step_uid(case_uid, step_code)
        if step_uid is None:
            return 0
        result = await self.session.execute(
            text(
                "UPDATE runtime.task t SET status = 'cancelled', cancelled_at = now(), "
                "updated_by = :sys FROM runtime.workflow_step_instance i "
                "WHERE i.uid = t.workflow_step_instance_uid AND i.workflow_step_uid = :step "
                "AND t.onboarding_case_uid = :c "
                "AND t.status IN ('open', 'in_progress')"
            ),
            {"sys": SYSTEM, "c": case_uid, "step": step_uid},
        )
        return int(result.rowcount)  # type: ignore[attr-defined]

    async def complete(
        self, task_uid: uuid.UUID, outcome: str, actor: str, note: str | None
    ) -> None:
        await self.session.execute(
            text(
                "UPDATE runtime.task SET status = 'done', outcome = :o, completed_by = :a, "
                "completed_at = now(), completion_note = :n, updated_by = :sys WHERE uid = :u"
            ),
            {"o": outcome, "a": actor, "n": note, "sys": SYSTEM, "u": task_uid},
        )
