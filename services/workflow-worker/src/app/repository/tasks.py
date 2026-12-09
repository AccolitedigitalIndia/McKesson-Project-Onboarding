"""Tasks: the work items people do, in ``runtime.task``.

A task is created from a ``create_task`` outbox row (by the executor's ``CreateTaskSender``),
completed by a person (``complete``), and listed for the people who work a queue. No function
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

from app.repository.intake import SYSTEM

OPEN_STATUSES = ("open", "in_progress")


@dataclass(frozen=True)
class TaskRow:
    uid: uuid.UUID
    tenant_uid: uuid.UUID
    onboarding_case_uid: uuid.UUID
    opportunity_id: str
    step_code: str | None
    queue_key: str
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


_SELECT = (
    "SELECT t.uid, t.tenant_uid, t.onboarding_case_uid, c.opportunity_id, s.code, q.queue_key, "
    "t.title, t.context, t.status, t.priority, t.due_at, t.completion_event_type, t.outcome, "
    "t.completed_by, t.completed_at, t.created_at, t.completion_event_status, "
    "t.completion_event_data, t.outbox_action_uid, c.owning_tenant_uid, t.for_role, "
    "t.for_user_type FROM runtime.task t "
    "JOIN runtime.onboarding_case c ON c.uid = t.onboarding_case_uid "
    "JOIN config.queue q ON q.uid = t.queue_uid "
    "LEFT JOIN runtime.workflow_step_instance i ON i.uid = t.workflow_step_instance_uid "
    "LEFT JOIN config.workflow_step s ON s.uid = i.workflow_step_uid "
)


def _row(r: Any) -> TaskRow:
    context = json.loads(r[7]) if isinstance(r[7], str) else r[7]
    return TaskRow(
        uid=r[0],
        tenant_uid=r[1],
        onboarding_case_uid=r[2],
        opportunity_id=r[3],
        step_code=r[4],
        queue_key=r[5],
        title=r[6],
        context=context,
        status=r[8],
        priority=r[9],
        due_at=r[10],
        completion_event_type=r[11],
        outcome=r[12],
        completed_by=r[13],
        completed_at=r[14],
        created_at=r[15],
        completion_event_status=r[16],
        completion_event_data=json.loads(r[17]) if isinstance(r[17], str) else r[17],
        outbox_action_uid=r[18],
        owning_tenant_uid=r[19],
        for_role=r[20],
        for_user_type=r[21],
    )


class TaskRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self,
        case_uid: uuid.UUID,
        queue_key: str,
        title: str,
        *,
        context: dict[str, Any] | None = None,
        step_instance_uid: uuid.UUID | None = None,
        outbox_action_uid: uuid.UUID | None = None,
        completion_event_type: str | None = None,
        completion_event_status: str | None = None,
        completion_event_data: dict[str, Any] | None = None,
        due_at: datetime | None = None,
        for_role: str | None = None,
        for_user_type: str | None = None,
    ) -> uuid.UUID:
        """A task in a queue, for an onboarding. The tenant and the priority are taken from the
        onboarding and the queue. Raises ``LookupError`` if either does not exist."""
        row = (
            await self.session.execute(
                text(
                    "SELECT c.tenant_uid, q.uid, q.priority_weight FROM runtime.onboarding_case c, "
                    "config.queue q WHERE c.uid = :c AND q.queue_key = :q"
                ),
                {"c": case_uid, "q": queue_key},
            )
        ).first()
        if row is None:
            raise LookupError("no such onboarding or queue")
        created = await self.session.execute(
            text(
                "INSERT INTO runtime.task (created_by, updated_by, tenant_uid, "
                "onboarding_case_uid, workflow_step_instance_uid, outbox_action_uid, queue_uid, "
                "title, context, completion_event_type, completion_event_status, "
                "completion_event_data, priority, due_at, for_role, for_user_type) "
                "VALUES (:sys, :sys, :t, :c, :i, :o, :q, "
                ":title, CAST(:ctx AS jsonb), :ev, :evs, CAST(:evd AS jsonb), :p, :due, "
                ":role, :utype) "
                "RETURNING uid"
            ),
            {
                "sys": SYSTEM,
                "t": row[0],
                "c": case_uid,
                "i": step_instance_uid,
                "o": outbox_action_uid,
                "q": row[1],
                "title": title,
                "ctx": json.dumps(context or {}, default=str),
                "ev": completion_event_type,
                "evs": completion_event_status,
                "evd": json.dumps(completion_event_data or {}),
                "p": max(int(row[2]), 1),
                "due": due_at,
                "role": for_role,
                "utype": for_user_type,
            },
        )
        uid: uuid.UUID = created.scalar_one()
        return uid

    async def ensure_queue(self, queue_key: str, name: str) -> None:
        """Make the queue if it is not there. Only for the queue of the tasks that stand in for an
        outside system (``manual`` adapters): it is created on first use, in a development
        environment, and no seed or migration has to know about it."""
        await self.session.execute(
            text(
                "INSERT INTO config.queue (created_by, updated_by, queue_key, name, roles) "
                "VALUES (:sys, :sys, :k, :n, ARRAY[CAST(:k AS text)]) "
                "ON CONFLICT (queue_key) DO NOTHING"
            ),
            {"sys": SYSTEM, "k": queue_key, "n": name},
        )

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
        """One task. ``lock`` holds its row until the transaction ends (to complete it)."""
        sql = _SELECT + "WHERE t.uid = :u" + (" FOR UPDATE OF t" if lock else "")
        row = (await self.session.execute(text(sql), {"u": task_uid})).first()
        return _row(row) if row else None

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
        return [_row(r) for r in rows]

    async def complete_document_requests(
        self, case_uid: uuid.UUID, document_type: str, actor: str
    ) -> int:
        """The open "upload this document" tasks of the onboarding, done: the document came."""
        result = await self.session.execute(
            text(
                "UPDATE runtime.task SET status = 'done', outcome = 'uploaded', "
                "completed_by = :a, completed_at = now(), updated_by = :sys "
                "WHERE onboarding_case_uid = :c AND status IN ('open', 'in_progress') "
                "AND queue_uid = (SELECT uid FROM config.queue "
                "WHERE queue_key = 'customer_documents') "
                "AND context->>'Document type' = :d"
            ),
            {"a": actor, "sys": SYSTEM, "c": case_uid, "d": document_type},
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
