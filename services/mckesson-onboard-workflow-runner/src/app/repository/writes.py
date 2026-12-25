"""Writes a Decision in one transaction (the caller's: it holds the onboarding's lock).

Step instances, outbox rows and the evaluation log. It does not commit. Nothing here logs a payload
or a value: ids and counts only (ADR-0005).

* A step instance is created (``previous`` is None) or moved to its new status.
* An action becomes an ``outbox_action`` row, ``pending``, with its adapter operation,
  template and audience looked up by key. The idempotency key is the onboarding's id and the
  action's own key, so two onboardings never collide, and an action queued before is not queued
  again (``ON CONFLICT DO NOTHING``).
* One ``evaluation_log`` row says which facts were true, where every step stood and which actions
  were queued or held. It holds no payload.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from typing import Any

from mckesson_logging import get_logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from workflow_engine.actions import PlannedAction
from workflow_engine.decision.models import Decision, StatusChange

from app.config_client import StepInfo
from app.config_client import current as current_catalog
from app.identity import current as current_identity
from app.repository.intake import SYSTEM
from app.repository.step1_clock import STEP as STEP1_CODE
from app.repository.step1_clock import Step1Clock

log = get_logger(__name__)


@dataclass(frozen=True)
class Saved:
    steps: int
    actions_queued: int
    actions_held: int


class DecisionWriter:
    """Writes a decision into the database inside the evaluation's transaction.

    Calls to the configurator-service and the user-service (``steps_of_version``, the milestone and
    reason lookups, ``parent_account``'s tenant name) are made while that transaction and the
    case's claim lock are open. They cannot be moved before the lock: which case is evaluated is
    known only once it is claimed. They are cheap by design: a published version's steps are kept
    for good, the rest for ``CACHE_SECONDS``, so only a cold cache (the first evaluation of a
    version, one a minute) waits for the network, bounded by the client's timeout (5 s); the lock
    is on that one case alone (other cases are claimed with SKIP LOCKED). An outage raises, the
    transaction rolls back and the attempt is not counted (``runtime.inbox``)."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def save(
        self,
        case_uid: uuid.UUID,
        decision: Decision,
        trigger_kind: str,
        event_uid: uuid.UUID | None,
        duration_ms: int,
    ) -> Saved:
        row = (
            await self.session.execute(
                text(
                    "SELECT tenant_uid, workflow_version_uid FROM runtime.onboarding_case "
                    "WHERE uid = :c"
                ),
                {"c": case_uid},
            )
        ).one()
        tenant_uid, version_uid = row[0], row[1]
        steps = {s.code: s for s in await current_catalog().steps_of_version(version_uid)}
        for change in decision.changes:
            await self._write_step(case_uid, tenant_uid, version_uid, steps[change.code], change)
        code_of = {s.uid: s.code for s in steps.values()}
        instances = {
            code_of[r[0]]: r[1]
            for r in await self.session.execute(
                text(
                    "SELECT i.workflow_step_uid, i.uid FROM runtime.workflow_step_instance i "
                    "WHERE i.onboarding_case_uid = :c "
                    "AND i.scope IN ('onboarding', 'account', 'form') "
                    "ORDER BY i.run_no"
                ),
                {"c": case_uid},
            )
            if r[0] in code_of
        }
        queued: set[str] = set()
        for planned in decision.actions:
            if await self._queue(case_uid, tenant_uid, instances.get(planned.step_code), planned):
                queued.add(planned.idempotency_key)
        for planned in decision.skipped:
            # came due while on hold: kept as done, never sent, so the resume does not plan it again
            await self._queue(
                case_uid, tenant_uid, instances.get(planned.step_code), planned, skipped=True
            )
        await self._write_clock_events(case_uid, tenant_uid, instances, decision)
        for change in decision.changes:
            if change.code == STEP1_CODE:
                await Step1Clock(self.session).step_moved(
                    case_uid,
                    tenant_uid,
                    change.status,
                    decision.evaluated_at,
                    instances.get(STEP1_CODE),
                )
        if decision.status_change is not None:
            await self.apply_status(case_uid, tenant_uid, decision.status_change)
        await self._log(
            case_uid,
            tenant_uid,
            version_uid,
            decision,
            queued,
            trigger_kind,
            event_uid,
            duration_ms,
        )
        return Saved(len(decision.changes), len(queued), len(decision.held))

    async def apply_status(
        self, case_uid: uuid.UUID, tenant_uid: uuid.UUID, change: StatusChange
    ) -> None:
        """Move the onboarding to the new status and keep the move in the history.

        The reason and who asked come from the current ``case_status`` decision, which the event
        recorded. Cancelling ends the onboarding (completed_at); resuming clears the reason.
        """
        asked = (
            await self.session.execute(
                text(
                    "SELECT details ->> 'reason', decided_by, details ->> 'note' "
                    "FROM runtime.onboarding_case_decision "
                    "WHERE onboarding_case_uid = :c AND kind = 'case_status' "
                    "AND onboarding_case_account_uid IS NULL AND is_current"
                ),
                {"c": case_uid},
            )
        ).first()
        reason_key, decided_by = (asked[0], asked[1]) if asked else (None, "controller")
        note = asked[2] if asked else None
        scope = {"on_hold": "hold", "cancelled": "cancel"}.get(change.status)
        reason_uid = None
        if scope is not None and reason_key is not None:
            reason_uid = await current_catalog().reason_code_uid(scope, reason_key)
        await self.session.execute(
            text(
                "UPDATE runtime.onboarding_case SET status = :s, reason_code_uid = :r, "
                "completed_at = CASE WHEN :s IN ('cancelled', 'complete') THEN now() "
                "ELSE completed_at END, "
                "updated_by = :sys WHERE uid = :c"
            ),
            {"s": change.status, "r": reason_uid, "c": case_uid, "sys": SYSTEM},
        )
        await self.session.execute(
            text(
                "INSERT INTO runtime.onboarding_status_history (created_by, tenant_uid, "
                "onboarding_case_uid, from_status, to_status, reason_code_uid, changed_by, note) "
                "VALUES (:sys, :t, :c, :f, :s, :r, :by, :note)"
            ),
            {
                "sys": SYSTEM,
                "t": tenant_uid,
                "c": case_uid,
                "f": change.previous,
                "s": change.status,
                "r": reason_uid,
                "by": decided_by,
                "note": note,
            },
        )
        await Step1Clock(self.session).status_moved(
            case_uid, tenant_uid, change.previous, change.status
        )
        if change.status == "on_hold":
            await self._pause_task_clocks(case_uid)
        elif change.previous == "on_hold":
            await self._resume_task_clocks(case_uid)
        if change.status == "cancelled":
            await self._end_open_work(case_uid)
        elif change.status == "complete":
            # closed: no task stays open on a finished case (the read-only notices too), but
            # the actions already queued (the last notifications) still go
            await self._end_open_work(case_uid, keep_queued=True)

    async def _pause_task_clocks(self, case_uid: uuid.UUID) -> None:
        """The case is on hold: its tasks' clocks stop and keep the time that was left (wall-clock
        seconds, whatever calendar counted them). Nothing escalates while a case is held."""
        paused = await self.session.execute(
            text(
                "UPDATE runtime.scheduled_event SET status = 'paused', "
                "paused_remaining_seconds = greatest(0, extract(epoch FROM due_at - now())), "
                "updated_by = :sys WHERE onboarding_case_uid = :c AND status = 'scheduled' "
                "AND source_kind = 'task_clock' RETURNING uid"
            ),
            {"sys": SYSTEM, "c": case_uid},
        )
        count = len(paused.all())
        if count:
            log.info("task_clocks_paused", onboarding_case_uid=str(case_uid), clocks=count)

    async def _resume_task_clocks(self, case_uid: uuid.UUID) -> None:
        """The hold is over: each stopped clock runs again for the time it had left."""
        resumed = await self.session.execute(
            text(
                "UPDATE runtime.scheduled_event SET status = 'scheduled', "
                "due_at = now() + make_interval(secs => paused_remaining_seconds), "
                "paused_remaining_seconds = NULL, updated_by = :sys "
                "WHERE onboarding_case_uid = :c AND status = 'paused' RETURNING uid"
            ),
            {"sys": SYSTEM, "c": case_uid},
        )
        count = len(resumed.all())
        if count:
            await self.session.execute(
                text(
                    "UPDATE runtime.task t SET due_at = (SELECT min(e.due_at) FROM "
                    "runtime.scheduled_event e WHERE e.workflow_step_instance_uid = "
                    "t.workflow_step_instance_uid AND e.source_kind = 'task_clock' "
                    "AND e.source_name = t.clock_name AND e.status = 'scheduled') "
                    "WHERE t.onboarding_case_uid = :c AND t.clock_name IS NOT NULL "
                    "AND t.status IN ('open', 'in_progress')"
                ),
                {"c": case_uid},
            )
            log.info("task_clocks_resumed", onboarding_case_uid=str(case_uid), clocks=count)

    async def _end_open_work(self, case_uid: uuid.UUID, *, keep_queued: bool = False) -> None:
        """The case ended (cancelled or closed): what was open is cancelled with it. Nothing is
        deleted, and what is already done stays done. The tasks nobody finished and the events
        scheduled for later are marked cancelled; the actions queued but not yet sent too, unless
        `keep_queued` (a closed case still sends its last notifications)."""
        tasks = await self.session.execute(
            text(
                "UPDATE runtime.task SET status = 'cancelled', cancelled_at = now(), "
                "updated_by = :sys WHERE onboarding_case_uid = :c "
                "AND status IN ('open', 'in_progress') RETURNING uid"
            ),
            {"sys": SYSTEM, "c": case_uid},
        )
        scheduled = await self.session.execute(
            text(
                "UPDATE runtime.scheduled_event SET status = 'cancelled', "
                "paused_remaining_seconds = NULL, updated_by = :sys "
                "WHERE onboarding_case_uid = :c AND status IN ('scheduled', 'paused') "
                "RETURNING uid"
            ),
            {"sys": SYSTEM, "c": case_uid},
        )
        queued_count = 0
        if not keep_queued:
            queued = await self.session.execute(
                text(
                    "UPDATE runtime.outbox_action SET status = 'cancelled', updated_by = :sys "
                    "WHERE onboarding_case_uid = :c AND status = 'pending' RETURNING uid"
                ),
                {"sys": SYSTEM, "c": case_uid},
            )
            queued_count = len(queued.all())
        log.info(
            "case_work_cancelled",
            onboarding_case_uid=str(case_uid),
            tasks=len(tasks.all()),
            scheduled_events=len(scheduled.all()),
            queued_actions=queued_count,
            queued_actions_kept=keep_queued,
        )

    async def _write_clock_events(
        self,
        case_uid: uuid.UUID,
        tenant_uid: uuid.UUID,
        instances: dict[str, uuid.UUID],
        decision: Decision,
    ) -> None:
        """An SLA clock starts or stops because a step moved. The key makes a repeat harmless."""
        for cc in decision.clock_changes:
            milestone = await current_catalog().sla_milestones_by_key(cc.milestone)
            if milestone is None:  # a milestone nobody defined starts and stops nothing
                continue
            await self.session.execute(
                text(
                    "INSERT INTO runtime.sla_clock_event (created_by, tenant_uid, "
                    "onboarding_case_uid, sla_milestone_uid, workflow_step_instance_uid, effect, "
                    "occurred_at, idempotency_key) "
                    "VALUES (:sys, :t, :c, :m, :i, :effect, :at, :key) "
                    "ON CONFLICT (idempotency_key) DO NOTHING"
                ),
                {
                    "sys": SYSTEM,
                    "t": tenant_uid,
                    "c": case_uid,
                    "i": instances.get(cc.step_code),
                    "effect": cc.effect,
                    "at": cc.occurred_at,
                    "key": f"{case_uid}:{cc.idempotency_key}",
                    "m": milestone.uid,
                },
            )

    async def _account_of_the_run(
        self, case_uid: uuid.UUID, tenant_uid: uuid.UUID, step: StepInfo
    ) -> uuid.UUID | None:
        """The account an instance of this step belongs to: the parent account for an account-scope
        step, none for the others."""
        return await self.parent_account(case_uid, tenant_uid) if step.scope == "account" else None

    async def parent_account(self, case_uid: uuid.UUID, tenant_uid: uuid.UUID) -> uuid.UUID:
        """The parent account of the onboarding, the one an account-scope step runs for. A start
        event with ``accounts`` made it; without them it is made here from the tenant (the tenant is
        the customer, the parent account)."""
        found = (
            await self.session.execute(
                text(
                    "SELECT uid FROM runtime.onboarding_case_account "
                    "WHERE onboarding_case_uid = :c AND parent_account_uid IS NULL"
                ),
                {"c": case_uid},
            )
        ).scalar_one_or_none()
        if found is not None:
            return uuid.UUID(str(found))
        tenants = await current_identity().tenants([tenant_uid])
        if tenant_uid not in tenants:
            raise LookupError("the tenant of the onboarding does not exist")
        made = (
            await self.session.execute(
                text(
                    "INSERT INTO runtime.onboarding_case_account (created_by, updated_by, "
                    "tenant_uid, onboarding_case_uid, account_key, name) "
                    "VALUES (:sys, :sys, :t, :c, 'parent', :name) RETURNING uid"
                ),
                {"sys": SYSTEM, "c": case_uid, "t": tenant_uid, "name": tenants[tenant_uid].name},
            )
        ).scalar_one()
        return uuid.UUID(str(made))

    async def _write_step(
        self,
        case_uid: uuid.UUID,
        tenant_uid: uuid.UUID,
        version_uid: uuid.UUID,
        step: StepInfo,
        change: Any,
    ) -> None:
        step_uid = step.uid
        params = {
            "sys": SYSTEM,
            "t": tenant_uid,
            "c": case_uid,
            "v": version_uid,
            "s": step_uid,
            "status": change.status,
            "run": change.run_no,
            "wait": list(change.waiting_on),
        }
        if change.previous is None:
            await self.session.execute(
                text(
                    "INSERT INTO runtime.workflow_step_instance (created_by, updated_by, "
                    "tenant_uid, onboarding_case_uid, workflow_version_uid, workflow_step_uid, "
                    "scope, onboarding_case_account_uid, scope_document_key, status, "
                    "run_no, waiting_on, started_at, done_at) "
                    "VALUES (:sys, :sys, :t, :c, :v, :s, :scope, "
                    "CAST(:a AS uuid), :form, "
                    ":status, :run, :wait, "
                    "CASE WHEN :status <> 'needs_attention' THEN now() END, "
                    "CASE WHEN :status = 'done' THEN now() END)"
                ),
                {
                    **params,
                    "scope": step.scope,
                    "a": await self._account_of_the_run(case_uid, tenant_uid, step),
                    "form": step.step_key if step.scope == "form" else None,
                },
            )
        else:
            await self.session.execute(
                text(
                    "UPDATE runtime.workflow_step_instance SET status = :status, "
                    "waiting_on = :wait, updated_by = :sys, "
                    "started_at = coalesce(started_at, CASE WHEN :status <> 'needs_attention' "
                    "THEN now() END), "
                    "done_at = CASE WHEN :status = 'done' THEN now() ELSE done_at END "
                    "WHERE onboarding_case_uid = :c AND workflow_step_uid = :s AND run_no = :run"
                ),
                params,
            )
        if change.status == "done":
            await self._cancel_step_timers(case_uid, step_uid, change.run_no)

    async def _cancel_step_timers(
        self, case_uid: uuid.UUID, step_uid: uuid.UUID, run_no: int
    ) -> None:
        """The step is done: the reminders and expiries it scheduled (Step 2's 48 hour reminder
        and 72 hour lock-out, once the customer signed in) are cancelled. The Service Bus message
        is not taken back (its sequence number is not kept), so the event still arrives; the door
        answers it and stores nothing (``is_cancelled_timer``). Only what the step's own
        actions scheduled: an SLA clock has its own stop, and an event already delivered stays
        delivered."""
        cancelled = await self.session.execute(
            text(
                "UPDATE runtime.scheduled_event e SET status = 'cancelled', updated_by = :sys "
                "FROM runtime.workflow_step_instance i "
                "WHERE e.workflow_step_instance_uid = i.uid AND i.onboarding_case_uid = :c "
                "AND i.workflow_step_uid = :s AND i.run_no = :run "
                "AND e.status = 'scheduled' AND e.source_kind = 'step_action' "
                "RETURNING e.event_type"
            ),
            {"sys": SYSTEM, "c": case_uid, "s": step_uid, "run": run_no},
        )
        types = sorted(row[0] for row in cancelled.all())
        if types:
            log.info(
                "step_timers_cancelled",
                onboarding_case_uid=str(case_uid),
                event_types=types,
            )

    async def _target(self, planned: PlannedAction) -> dict[str, Any]:
        """The ids of the adapter operation, template and audience the action names."""
        payload = planned.payload
        found: dict[str, Any] = {"op": None, "tpl": None, "aud": None}
        if planned.action_type == "call_adapter":
            adapter, _, operation = str(payload["operation"]).partition(".")
            found["op"] = await current_catalog().adapter_operation_uid(adapter, operation)
        elif planned.action_type == "send_notice":
            found["tpl"] = await current_catalog().notification_template_uid(payload["template"])
            found["aud"] = await current_catalog().notification_audience_uid(payload["audience"])
        return found

    async def _queue(
        self,
        case_uid: uuid.UUID,
        tenant_uid: uuid.UUID,
        instance_uid: uuid.UUID | None,
        planned: PlannedAction,
        skipped: bool = False,
    ) -> bool:
        target = await self._target(planned)
        payload = {**planned.payload, "onboarding_id": str(case_uid)}
        result = await self.session.execute(
            text(
                "INSERT INTO runtime.outbox_action (created_by, updated_by, tenant_uid, "
                "onboarding_case_uid, workflow_step_instance_uid, action_type, "
                "adapter_operation_uid, notification_template_uid, "
                "notification_audience_uid, payload, idempotency_key, status, last_error) "
                "VALUES (:sys, :sys, :t, :c, :i, :type, :op, :tpl, :aud, "
                "CAST(:payload AS jsonb), :key, :status, :err) "
                "ON CONFLICT (idempotency_key) DO NOTHING RETURNING uid"
            ),
            {
                "sys": SYSTEM,
                "t": tenant_uid,
                "c": case_uid,
                "i": instance_uid,
                "type": planned.action_type,
                "payload": json.dumps(payload, default=str),
                "key": f"{case_uid}:{planned.idempotency_key}",
                "status": "done" if skipped else "pending",
                "err": "Not sent: it came due while the onboarding was on hold"
                if skipped
                else None,
                **target,
            },
        )
        return result.first() is not None

    async def _log(
        self,
        case_uid: uuid.UUID,
        tenant_uid: uuid.UUID,
        version_uid: uuid.UUID,
        decision: Decision,
        queued: set[str],
        trigger_kind: str,
        event_uid: uuid.UUID | None,
        duration_ms: int,
    ) -> None:
        steps = [
            {"step": r.code, "state": r.state, "saved": r.saved_status}
            for r in decision.step_results
        ]
        actions = [
            {
                "step": p.step_code,
                "position": p.position,
                "type": p.action_type,
                "target": p.target,
                "queued": p.idempotency_key in queued,
                "held": held,
                "missing": list(p.missing),
            }
            for held, group in ((False, decision.actions), (True, decision.held))
            for p in group
        ]
        await self.session.execute(
            text(
                "INSERT INTO runtime.evaluation_log (created_by, tenant_uid, "
                "onboarding_case_uid, event_inbox_uid, trigger_kind, workflow_version_uid, "
                "facts, step_results, actions, duration_ms) "
                "VALUES (:sys, :t, :c, :e, :kind, :v, CAST(:facts AS jsonb), "
                "CAST(:steps AS jsonb), CAST(:actions AS jsonb), :ms)"
            ),
            {
                "sys": SYSTEM,
                "t": tenant_uid,
                "c": case_uid,
                "e": event_uid,
                "kind": trigger_kind,
                "v": version_uid,
                "facts": json.dumps(decision.facts),
                "steps": json.dumps(steps),
                "actions": json.dumps(actions),
                "ms": duration_ms,
            },
        )
