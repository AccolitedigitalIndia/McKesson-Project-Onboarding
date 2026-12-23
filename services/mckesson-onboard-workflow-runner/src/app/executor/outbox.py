"""The action executor: sends the outbox rows the controller queued.

Triggered the way the controller is (see ``runtime/inbox.py``):

1. After an evaluation that queued actions, the controller sends a signal (``notify_outbox``:
   ``pg_notify`` on ``OUTBOX_CHANNEL``, delivered at its commit).
2. ``run_executor`` wakes on it, or on a timer if no signal came. The signal is a hint and can be
   lost; the timer guarantees a row is found, and is also what finds a *failed* row whose backoff
   has passed (time passing is not an event).
3. ``scan_outbox`` **scans the table**: it claims one due row at a time, sends it with the sender of
   its type, and commits. It repeats until nothing is due.

**Claiming** is ``FOR UPDATE SKIP LOCKED`` in its own short transaction: the row becomes
``processing`` (``claimed_at``, ``claimed_by``) and the lock is released, so a slow send holds no
lock and several executors never take the same row. A row left ``processing`` by an executor that
died is claimed again after ``claim_timeout_seconds``.

**Sending** runs in a second transaction with the sender's own database work, and the row is marked
``done`` (``sent_at``) in that same transaction. An outside call cannot be part of a database
transaction, so a sender that makes one must be safe to repeat (the idempotency key is in the row).

**A failure** (an exception from ``send``) rolls the sending transaction back, then, in a new one,
counts the attempt (``retry_count``, ``last_error`` = the exception type, never its message) and
sets ``next_attempt_at`` with an exponential backoff. After ``outbox_max_attempts`` attempts, or at
once for a ``PermanentFailure``, the row is ``dead_letter`` and an ``executor.call.failed`` event is
put in the inbox so the controller sees it. If the row is later replayed
(``POST /outbox/{id}/retry``) and succeeds, an **``executor.replay.succeeded``** event is put in
the inbox, in the transaction that marks it done. Both numbers are parameters of the
configurator-service (``outbox_max_attempts``, ``outbox_retry_base_seconds``), read when a row
fails.

A row whose kind has no sender registered is not claimed at all (see ``factory.py``), and a
``call_adapter`` row is claimed only for an operation that has an adapter
(``adapters/factory.py``). Nothing here logs a payload or a value: ids, counts and exception
types only (ADR-0005).
"""

from __future__ import annotations

import asyncio
import functools
import json
import os
import socket
import time
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field

from mckesson_db.workflow_constants import ActionType
from mckesson_logging import get_logger, log_context
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.base import AdapterError
from app.channels import INBOX_CHANNEL, OUTBOX_CHANNEL
from app.clients.errors import ServiceUnavailable
from app.config_client import ConfigUnavailable
from app.config_client import current as current_catalog
from app.errors import OUTAGE_GIVE_UP_SECONDS, ApiError, is_outage, next_outage_note, outage_delay
from app.executor.base import OutboxItem, PermanentFailure, SendContext, VendorFailure
from app.executor.factory import SenderFactory
from app.executor.senders.adapter import answer_text
from app.executor.services import ExecutorServices
from app.identity import IdentityUnavailable
from app.invitation_client import InvitationServiceError
from app.repository.intake import SYSTEM, IntakeRepository
from app.repository.parameters import whole_number
from app.repository.tasks import TaskRepository
from app.runtime.intake import accept_event
from app.schemas import EventIn, Subject

log = get_logger(__name__)

Sessions = async_sessionmaker[AsyncSession]

DEFAULT_MAX_ATTEMPTS = 5  # used only if the configurator-service has no usable outbox_max_attempts
DEFAULT_RETRY_BASE_SECONDS = 30
MAX_BACKOFF_SECONDS = 3600
# A row that waits after the user-service or the configurator-service was down (not an attempt)
# keeps the count and the time of the first outage in ``last_error`` (see ``errors``): after
# ``OUTAGE_GIVE_UP_SECONDS`` from THAT outage the failure counts as an ordinary attempt.


DEFAULT_CLAIM_TIMEOUT_SECONDS = 300
# A send that takes longer is a failed attempt (retried with a back-off). The claim must outlast it
# by a wide margin, or a slow send is claimed again by another worker while it is still running and
# the action goes out twice: a claim is never shorter than twice the send timeout.
DEFAULT_SEND_TIMEOUT_SECONDS = 150  # two tries of a 60 s lookup, and the answer
FAILED_EVENT_TYPE = "executor.call.failed"
REPLAY_SUCCEEDED_EVENT_TYPE = "executor.replay.succeeded"
# When an action that creates the onboarding's own entities (S01's ``onboard.*``) is dead-lettered
# the onboarding cannot go on, so staff get a task. TODO: an exception type for it, too.
STAFF_ROLE, STAFF_USER_TYPE = "onboarding.specialist", "internal"
# Any other action that fails for a reason other than a connection failure alerts the Team Lead
# (MPL-1064 AC8); see ``_why_no_lead_task``.
LEAD_ROLE = "onboarding.team_lead"
SETUP_OPERATION_PREFIX = "onboard."
# The contact email check holds the release (Sales already answered): a check that can never answer
# must be seen too, so it is raised like a setup failure.
STAFF_TASK_OPERATIONS = frozenset({"contact_email.check"})
# a case in one of these raises no Team Lead task for a failed action
CLOSED_STATUSES = frozenset({"cancelled", "complete"})

# A row the sweep could not make a task for is left alone for this long by this process (so a row
# that can never make one, such as a case that is gone, is tried and logged once an hour).
SWEEP_BACKOFF_SECONDS = 3600.0
_sweep_tried: dict[uuid.UUID, float] = {}  # outbox_action uid -> time.monotonic() of the last miss


def worker_name() -> str:
    return f"{socket.gethostname()}:{os.getpid()}"


async def notify_outbox(session: AsyncSession) -> None:
    """Wake an executor. Call it in the transaction that queued the actions: delivered at commit."""
    await session.execute(text("SELECT pg_notify(:ch, 'outbox')"), {"ch": OUTBOX_CHANNEL})


@dataclass
class ScanResult:
    sent: int = 0
    retried: int = 0
    dead: int = 0
    uids: list[uuid.UUID] = field(default_factory=list)


async def claim_next(
    session: AsyncSession,
    types: Sequence[str],
    worker: str,
    claim_timeout_seconds: int,
    exclude: Sequence[uuid.UUID] = (),
    adapter_operations: Sequence[str] = (),
) -> OutboxItem | None:
    """Take the longest-waiting due row of a kind that can be sent, or None. Commits nothing."""
    row = (
        await session.execute(
            text(
                "SELECT uid, tenant_uid, onboarding_case_uid, workflow_step_instance_uid, "
                "action_type, payload, retry_count, idempotency_key, "
                "extract(epoch FROM now() - created_at), last_error FROM runtime.outbox_action "
                "WHERE action_type = ANY(:types) AND uid <> ALL(:exclude) "
                "AND (action_type <> 'call_adapter' OR payload->>'operation' = ANY(:ops)) AND ("
                "(status IN ('pending', 'failed') AND next_attempt_at <= now()) "
                "OR (status = 'processing' "
                "AND claimed_at < now() - make_interval(secs => :stale))) "
                "ORDER BY next_attempt_at, created_at, uid FOR UPDATE SKIP LOCKED LIMIT 1"
            ),
            {
                "types": list(types),
                "exclude": list(exclude),
                "ops": list(adapter_operations),
                "stale": claim_timeout_seconds,
            },
        )
    ).first()
    if row is None:
        return None
    await session.execute(
        text(
            "UPDATE runtime.outbox_action SET status = 'processing', claimed_at = now(), "
            "claimed_by = :w, updated_by = :sys WHERE uid = :u"
        ),
        {"w": worker, "sys": SYSTEM, "u": row[0]},
    )
    payload = json.loads(row[5]) if isinstance(row[5], str) else row[5]
    return OutboxItem(
        row[0], row[1], row[2], row[3], row[4], payload, row[6], row[7], float(row[8]), row[9]
    )


async def claim_one(
    session: AsyncSession, uid: uuid.UUID, worker: str, claim_timeout_seconds: int
) -> OutboxItem | None:
    """Take this one row, for the Temporal ``execute_action`` activity, or None if it cannot be
    taken (it is gone, already finished, or being sent by someone whose claim has not expired).

    Unlike ``claim_next`` it does not look at ``next_attempt_at``: when Temporal runs the action it
    decides when (its retry back-off), not the row. Commits nothing."""
    row = (
        await session.execute(
            text(
                "SELECT uid, tenant_uid, onboarding_case_uid, workflow_step_instance_uid, "
                "action_type, payload, retry_count, idempotency_key FROM runtime.outbox_action "
                "WHERE uid = :u AND (status IN ('pending', 'failed') OR (status = 'processing' "
                "AND claimed_at < now() - make_interval(secs => :stale))) "
                "FOR UPDATE SKIP LOCKED"
            ),
            {"u": uid, "stale": claim_timeout_seconds},
        )
    ).first()
    if row is None:
        return None
    await session.execute(
        text(
            "UPDATE runtime.outbox_action SET status = 'processing', claimed_at = now(), "
            "claimed_by = :w, updated_by = :sys WHERE uid = :u"
        ),
        {"w": worker, "sys": SYSTEM, "u": uid},
    )
    payload = json.loads(row[5]) if isinstance(row[5], str) else row[5]
    return OutboxItem(row[0], row[1], row[2], row[3], row[4], payload, row[6], row[7])


async def _mark_done(session: AsyncSession, uid: uuid.UUID) -> None:
    await session.execute(
        text(
            "UPDATE runtime.outbox_action SET status = 'done', sent_at = now(), last_error = NULL, "
            "claimed_at = NULL, claimed_by = NULL, updated_by = :sys WHERE uid = :u"
        ),
        {"sys": SYSTEM, "u": uid},
    )


async def _defer(
    sessions: Sessions, item: OutboxItem, error_type: str, note: str, count: int
) -> tuple[int, int]:
    """The user-service or the configurator-service was down: the row waits and goes again, and the
    attempt is NOT counted (an outage must not dead-letter work that is fine). It reads no
    parameter, so it cannot fail for the same reason. Returns (outage count, wait in seconds)."""
    delay = outage_delay(count)
    async with sessions() as session:
        await session.execute(
            text(
                "UPDATE runtime.outbox_action SET status = 'failed', last_error = :e, "
                "claimed_at = NULL, claimed_by = NULL, "
                "next_attempt_at = now() + make_interval(secs => :delay), updated_by = :sys "
                "WHERE uid = :u"
            ),
            {
                "e": note,
                "delay": delay,
                "sys": SYSTEM,
                "u": item.uid,
            },
        )
        await session.commit()
    return count, delay


async def _record_failure(
    sessions: Sessions,
    item: OutboxItem,
    error_type: str,
    permanent: bool,
    services: ExecutorServices | None = None,
    vendor_failure: bool = False,
    connection_failure: bool = False,
) -> str:
    """Count the failed attempt in a new transaction. Returns ``failed`` or ``dead_letter``.

    The new state is always written. What a dead letter ALSO does (the event for the controller and
    the staff task) needs the configurator-service or the user-service, and either may be down:
    that is logged and left out (the event goes in without its definition), and so is any other
    error of those two steps: each runs in a savepoint and never rolls the recording back, or the
    row would stay ``processing`` until its claim goes stale and never reach ``dead_letter``. A
    setup row's staff task left out here is made later by ``raise_missing_staff_tasks`` (the
    executor's scan runs it), since a row that reached ``dead_letter`` is never sent again by
    itself.

    ``vendor_failure``: the outside system could not do it (not a mistake in our own data or
    configuration). When such a call is dead-lettered, the onboarding is told with an ``error``
    answer, so its rules can raise the task for the team lead.

    ``connection_failure``: the action failed because something could not be reached
    (``is_connection_failure``). Such a dead letter raises no Team Lead task."""
    async with sessions() as session:
        attempts = item.retry_count + 1
        # a failure is recorded even when the configurator-service is down: the defaults apply
        max_attempts = await whole_number(
            session,
            "outbox_max_attempts",
            item.onboarding_case_uid,
            DEFAULT_MAX_ATTEMPTS,
            default_when_unavailable=True,
        )
        base = await whole_number(
            session,
            "outbox_retry_base_seconds",
            item.onboarding_case_uid,
            DEFAULT_RETRY_BASE_SECONDS,
            default_when_unavailable=True,
        )
        dead = permanent or attempts >= max_attempts
        delay = min(base * 2 ** (attempts - 1), MAX_BACKOFF_SECONDS)
        await session.execute(
            text(
                "UPDATE runtime.outbox_action SET status = :status, retry_count = :n, "
                "last_error = :e, claimed_at = NULL, claimed_by = NULL, "
                "next_attempt_at = CASE WHEN :dead THEN next_attempt_at "
                "ELSE now() + make_interval(secs => :delay) END, updated_by = :sys "
                "WHERE uid = :u"
            ),
            {
                "status": "dead_letter" if dead else "failed",
                "n": attempts,
                "e": error_type,
                "dead": dead,
                "delay": delay,
                "sys": SYSTEM,
                "u": item.uid,
            },
        )
        if dead:
            await _after_dead_letter(
                session,
                item,
                error_type,
                services=services,
                vendor_failure=vendor_failure,
                connection_failure=connection_failure,
            )
        await session.commit()
        return "dead_letter" if dead else "failed"


async def _after_dead_letter(
    session: AsyncSession,
    item: OutboxItem,
    error_type: str,
    *,
    services: ExecutorServices | None = None,
    vendor_failure: bool = False,
    connection_failure: bool = False,
) -> None:
    """The controller's event, the failure answer (a vendor failure the workflow models) and the
    staff task of a dead letter, in that order, each in a savepoint (a failure leaves no half
    work). An outage of a dependency is a warning, any other error is logged with its traceback
    (ERROR); neither stops the recording of the dead letter.

    The staff task is told whether a NEW failure answer went in (``modelled``): only then do the
    workflow's rules raise the Team Lead's task. An answer that was refused, or dropped as a
    duplicate (a second dead letter after a replay keeps the first answer's key), leaves the
    generic Team Lead task to the executor."""
    await _run_step(session, item, error_type, "controller_event", _tell_the_controller)
    modelled = False
    if vendor_failure and services is not None:
        modelled = await _raise_failure_answer(session, item, services)
    staff_task = functools.partial(
        _raise_staff_task,
        connection_failure=connection_failure,
        modelled=modelled,
        sender_task=sender_owns_task(item, services),
    )
    await _run_step(session, item, error_type, "staff_task", staff_task)


async def _run_step(
    session: AsyncSession,
    item: OutboxItem,
    error_type: str,
    name: str,
    step: Callable[[AsyncSession, OutboxItem, str], Awaitable[object]],
) -> None:
    """One step of ``_after_dead_letter`` in a savepoint; its failure is logged, never raised."""
    try:
        async with session.begin_nested():
            await step(session, item, error_type)
    except Exception as exc:
        if isinstance(exc, ConfigUnavailable | IdentityUnavailable) or is_outage(exc):
            log.warning(
                f"{name}_not_raised",
                reason="dependency_unavailable",
                error=type(exc).__name__,
                outbox_action_uid=str(item.uid),
            )
        else:
            log.exception(
                f"{name}_not_raised",
                reason="error",
                error=type(exc).__name__,
                outbox_action_uid=str(item.uid),
            )


async def run_missing_staff_tasks(
    sessions: Sessions, stop: asyncio.Event, every_seconds: float
) -> None:
    """The timer loop of the sweep below (Temporal runs the sends, nothing else calls it): one pass
    every ``every_seconds`` until ``stop`` is set. A failed pass is logged and tried again."""
    while not stop.is_set():
        try:
            made = await raise_missing_staff_tasks(sessions)
            if made:
                log.info("missing_staff_tasks_raised", count=made)
        except Exception:
            log.exception("missing_staff_tasks_sweep_failed")
        try:
            await asyncio.wait_for(stop.wait(), timeout=every_seconds)
        except TimeoutError:
            pass


async def raise_missing_staff_tasks(sessions: Sessions, limit: int = 20) -> int:
    """Make the staff task of every dead-lettered setup row that has none (the user-service or the
    configurator-service was down when the row dead-lettered, or the step failed). Returns how many
    were made. Repeat-safe: a row with a task is not selected, and ``_raise_staff_task`` itself
    makes none for a row that has one.

    Two replicas may run it at once: the rows are locked (``FOR UPDATE SKIP LOCKED``) until the pass
    commits, so each row is worked by one replica and gets one task. A row whose task cannot be made
    (not an outage, a bug or bad data) is stamped ``updated_at = now()`` after the pass, and the
    rows are taken oldest first: it goes to the back of the line, so ``limit`` rows that fail for
    good cannot starve the ones behind them. The same goes for a row that makes no task without an
    error (``_raise_staff_task`` returns False).

    The row locks are held across up to ``limit`` calls of ``_raise_staff_task``. That is safe
    because ``TaskRepository.create`` touches only the database (no outbound call, no clock
    lookup for a staff task), so no connection or lock waits on another service.

    Back-off: a row that made no task (``_raise_staff_task`` returned False, or a non-outage error)
    is not tried again by this process for ``SWEEP_BACKOFF_SECONDS`` (kept in memory: a restart
    tries it once more), so a row that can never make a task costs one attempt and one log line an
    hour, not one every pass. The price: such a row that becomes makeable (say the case appears
    later) waits up to that hour for its task. A row that failed because a service was down
    (an outage) gets NO back-off: it only goes to the back of the line and is tried again on the
    next pass, so the task is made as soon as the service is back. The back-off is recorded only
    after the pass commits, so a failed commit hides nothing."""
    now_mono = time.monotonic()
    for uid in [u for u, at in _sweep_tried.items() if now_mono - at >= SWEEP_BACKOFF_SECONDS]:
        del _sweep_tried[uid]
    skip = list(_sweep_tried)
    async with sessions() as session:
        rows = (
            await session.execute(
                text(
                    "SELECT uid, tenant_uid, onboarding_case_uid, workflow_step_instance_uid, "
                    "action_type, payload, retry_count, idempotency_key, "
                    "extract(epoch FROM now() - created_at), last_error "
                    "FROM runtime.outbox_action o WHERE status = 'dead_letter' "
                    "AND action_type = 'call_adapter' AND payload->>'operation' LIKE :prefix "
                    "AND NOT EXISTS "
                    "(SELECT 1 FROM runtime.task t WHERE t.outbox_action_uid = o.uid) "
                    "AND NOT (o.uid = ANY(CAST(:skip AS uuid[]))) "
                    "ORDER BY updated_at, uid LIMIT :n FOR UPDATE OF o SKIP LOCKED"
                ),
                {"prefix": f"{SETUP_OPERATION_PREFIX}%", "n": limit, "skip": skip},
            )
        ).all()
        made = 0
        not_made: list[uuid.UUID] = []  # every row that made no task: to the back of the line
        # of those, the ones to leave alone for an hour (not an outage)
        backed_off: list[uuid.UUID] = []
        for row in rows:
            payload = json.loads(row[5]) if isinstance(row[5], str) else row[5]
            # ``retry_count`` already counts the failed attempts: the task adds one itself
            item = OutboxItem(
                row[0],
                row[1],
                row[2],
                row[3],
                row[4],
                payload,
                max(int(row[6]) - 1, 0),
                row[7],
                float(row[8]),
                row[9],
            )
            try:
                async with session.begin_nested():
                    raised = await _raise_staff_task(session, item, str(row[9] or "unknown"))
                if raised:
                    made += 1
                else:
                    # nothing was made (no such onboarding, not a setup row): same as a failure,
                    # the row goes to the back of the line so it cannot starve the ones behind it
                    not_made.append(item.uid)
                    backed_off.append(item.uid)
            except Exception as exc:
                (log.warning if is_outage(exc) else log.exception)(
                    "staff_task_not_raised",
                    reason="dependency_unavailable" if is_outage(exc) else "error",
                    error=type(exc).__name__,
                    outbox_action_uid=str(item.uid),
                )
                not_made.append(item.uid)
                if not is_outage(exc):
                    backed_off.append(item.uid)
        if not_made:
            # to the back of the line (see the docstring); the rows are still locked by this pass
            await session.execute(
                text(
                    "UPDATE runtime.outbox_action SET updated_at = now(), updated_by = :sys "
                    "WHERE uid = ANY(CAST(:uids AS uuid[]))"
                ),
                {"sys": SYSTEM, "uids": not_made},
            )
        await session.commit()
    # only once the pass is committed: a failed commit made nothing, so nothing is hidden
    at = time.monotonic()
    for uid in backed_off:
        _sweep_tried[uid] = at
    if made:
        log.info("staff_tasks_swept", made=made)
    return made


async def _raise_failure_answer(
    session: AsyncSession, item: OutboxItem, services: ExecutorServices
) -> bool:
    """A lookup that failed for good answers ``error`` with its failure field set (``npi_failed``),
    through the same door as a real answer. The workflow's rules take it from there: the case is not
    stopped, and a task tells the team lead. An operation whose failure the workflow does not model
    answers nothing. The answer is never allowed to stop the failure being recorded.

    Returns True only when a NEW answer went in (so the workflow will raise the Team Lead's task):
    False for an operation the workflow does not model, a refused answer, or a duplicate (the key
    is fixed per row, so a second dead letter after a replay is dropped)."""
    if item.action_type != "call_adapter":
        return False
    operation = str(item.payload.get("operation", ""))
    modelled = services.adapters.failure_answer(operation)
    if modelled is None:
        return False
    event_type, failed_field = modelled
    try:
        async with session.begin_nested():  # a refused answer leaves nothing behind
            accepted = await accept_event(
                IntakeRepository(session),
                EventIn(
                    event_type=event_type,
                    dedupe_key=f"adapter:{item.uid}:failed",
                    subject=Subject(onboarding_id=item.onboarding_case_uid),
                    status="error",
                    values={failed_field: True},
                ),
                services.event_actions,
                commit=False,
                description=answer_text(operation, "error"),
                caller_kind="system",
            )
    except Exception as exc:  # the savepoint isolates it; the failure must still be recorded
        log.warning(
            "adapter_failure_not_answered",
            operation=operation,
            error_class=type(exc).__name__,
            code=exc.code if isinstance(exc, ApiError) else None,
            outbox_action_uid=str(item.uid),
        )
        return False
    if accepted.duplicate or accepted.ignored:
        log.info(
            "adapter_failure_not_answered",
            operation=operation,
            reason="duplicate" if accepted.duplicate else "ignored",
            outbox_action_uid=str(item.uid),
        )
        return False
    log.info(
        "adapter_failure_answered",
        operation=operation,
        outbox_action_uid=str(item.uid),
        onboarding_case_uid=str(item.onboarding_case_uid),
    )
    return True


_ACTION_NAMES = {
    "invite_user": "User invitation",
    "create_credit_application": "Credit application",
    "send_credit_package": "Credit package",
    "create_task": "Task",
    "call_adapter": "Outside call",
    "send_notice": "Notice",
}


def _action_name(item: OutboxItem) -> str:
    """What the action is, in words, for the inbox: ``User invitation``, ``Task 'Launch the
    onboarding'``, ``Outside call hibcc.lookup``. The payload parts used here name the action and
    hold no personal data (a task's context and an adapter's inputs, which do, are not read)."""
    name = _ACTION_NAMES.get(item.action_type, item.action_type)
    detail = item.payload.get("operation") or item.payload.get("template")
    if item.action_type == "create_task" and item.payload.get("title"):
        detail = f"'{item.payload['title']}'"
    return f"{name} {detail}" if detail else name


async def _tell_the_controller(session: AsyncSession, item: OutboxItem, error_type: str) -> None:
    """An ``executor.call.failed`` event in the inbox, so the controller sees a dead letter."""
    attempts = item.retry_count + 1
    # a replay that dead-letters again is a new failure: the key counts the dead letters of the row
    generation = await _generations(session, item, "dead_letter") + 1
    await _raise_event(
        session,
        item,
        FAILED_EVENT_TYPE,
        f"executor:{item.uid}:dead_letter:{generation}",
        f"{_action_name(item)} failed after {attempts} attempt{'s' if attempts != 1 else ''}"
        f" ({error_type}); it can be replayed",
        {"error_type": error_type, "attempts": str(attempts)},
    )


# The task for each setup operation: (title, what to do, the event completing the task raises).
# A failed validation is the chance to correct the details: completing the task restarts S01.
_STAFF_TASK_DEFAULT = (
    "Onboarding setup failed: {operation}",
    "Fix the cause, then replay the action (Retry in the Workflow Test Console). "
    "The onboarding stays at S01 until it succeeds; it closes this task.",
    None,
)
_LEAD_TASK = (
    "An action failed: {operation}",
    "Fix the cause, then replay the action. The replay closes this task.",
    None,
)
_STAFF_TASKS = {
    "contact_email.check": (
        "The contact email could not be checked: release waits",
        "Fix the cause (user-service, or the contact_email rule the workflow version pins), then "
        "replay the action (Retry in the Workflow Runner). The case cannot be released until the "
        "check answers; the replay closes this task.",
        None,
    ),
    "onboard.validate_records": (
        "The onboarding details need correcting",
        "Correct the details (send the corrected request for the opportunity again), then "
        "complete this task: S01 starts again from the latest request and its actions run once "
        "more. The onboarding stays at S01 until the records pass the check.",
        "onboard.setup.restarted",
    ),
}


def _is_setup(item: OutboxItem) -> bool:
    operation = str(item.payload.get("operation", ""))
    return item.action_type == "call_adapter" and (
        operation.startswith(SETUP_OPERATION_PREFIX) or operation in STAFF_TASK_OPERATIONS
    )


def is_connection_failure(exc: BaseException) -> bool:
    """The action failed because something could not be reached: an internal service's outage
    (``is_outage``), an outside system or a service that did not answer (``AdapterError``, such as
    ``VendorUnavailable``; ``ServiceUnavailable``; a retryable ``InvitationServiceError``), or the
    send ran out of time. A ``PermanentFailure`` never is one, even when its label says timeout
    (``VendorFailure`` of a call that may not be repeated). Nor is a ``ServiceUnavailable`` that
    is ``misconfigured`` (401, 403, or a 404 with no error code: our token, permission or URL is
    wrong).
    Limitation: ``guarded`` (adapters/onboarding.py) wraps a ``ServiceUnavailable`` in a plain
    ``AdapterError`` and the flag is lost; it is used only by the ``onboard.*`` setup operations,
    which get their staff task whatever the kind."""
    if is_outage(exc):
        return True
    if isinstance(exc, PermanentFailure):
        return False
    if isinstance(exc, ServiceUnavailable):
        return not exc.misconfigured
    if isinstance(exc, InvitationServiceError):
        return exc.retryable  # timeout, unreachable, 5xx, 429
    return isinstance(exc, AdapterError | TimeoutError)


def sender_owns_task(item: OutboxItem, services: ExecutorServices | None) -> bool:
    """The row's own sender may make a task keyed on the row (``runtime.task.outbox_action_uid`` is
    unique, and the sender looks it up with ``for_outbox`` to make it once): ``create_task``
    always; ``invite_user`` in manual mode (``senders/invite.py``); ``call_adapter`` in manual mode
    for an operation that is not live (``senders/adapter.py``; whether the operation then asks a
    person is known only when it is sent, so every such row counts). With no ``services`` the mode
    is not known, so those two count too. The executor makes no Team Lead task for such a row (the
    sender would find it on replay and skip the real task), and a successful replay never closes
    the task of such a row (it is the sender's)."""
    if item.action_type == ActionType.CREATE_TASK:
        return True
    if item.action_type == ActionType.INVITE_USER:
        return services is None or services.adapters.manual
    if item.action_type == ActionType.CALL_ADAPTER:
        if services is None:
            return True
        operation = str(item.payload.get("operation", ""))
        return services.adapters.manual and not services.adapters.is_live(operation)
    return False


def _why_no_lead_task(
    *, connection_failure: bool, modelled: bool, case_closed: bool, sender_task: bool = False
) -> str | None:
    """Why a dead letter that is not a setup row raises no Team Lead task, or None when it raises
    one (MPL-1064 AC8: a failure for a reason other than a connection failure tells the Team Lead).

    * ``connection_failure``: something could not be reached; that is not an AC8 failure.
    * ``modelled``: the workflow models the failure, and its rules already raise the Team Lead's
      task (``_raise_failure_answer``): a second one would be a duplicate.
    * ``case_closed``: the case is cancelled or complete; nobody has anything left to do.
    * ``sender_task``: the row's sender owns the task keyed on the row (``sender_owns_task``)."""
    if sender_task:
        return "sender_owns_task"
    if connection_failure:
        return "connection_failure"
    if modelled:
        return "modelled_by_workflow"
    if case_closed:
        return "case_closed"
    return None


async def _case_closed(session: AsyncSession, case_uid: uuid.UUID) -> bool:
    status = await session.scalar(
        text("SELECT status FROM runtime.onboarding_case WHERE uid = :c"), {"c": case_uid}
    )
    return status in CLOSED_STATUSES


async def _raise_staff_task(
    session: AsyncSession,
    item: OutboxItem,
    error_type: str,
    *,
    connection_failure: bool = False,
    modelled: bool = False,
    sender_task: bool = False,
) -> bool:
    """A task for staff when an action is dead-lettered. A setup row (S01) gets one for
    ``STAFF_ROLE``: the onboarding sits at S01 until it is replayed, and nobody would otherwise see
    it. Any other row gets one for ``LEAD_ROLE``, unless ``_why_no_lead_task`` says otherwise.
    Created once for the row (a second dead letter after a replay finds it, and opens it again if a
    person had closed it). It holds the
    operation, the error's type and the attempts: no personal data. The caller keeps a failure here
    from stopping the failure being recorded. Nothing is re-run: a dead letter is replayed only by
    a person. Returns True when it made the task, False when it made none (the row has a task
    already, no Team Lead task is wanted, or the onboarding is gone)."""
    repo = TaskRepository(session)
    setup = _is_setup(item)
    operation = str(item.payload.get("operation") or item.action_type)
    if await repo.for_outbox(item.uid) is not None:
        # The row has its task for good. Still open: that alert stands. Closed (a person answered
        # it and the replay failed again): open it again, or nobody is told of the second failure.
        # The same rules as for a first task apply (a closed case, an outage and so on).
        if not setup and _why_no_lead_task(
            connection_failure=connection_failure,
            modelled=modelled,
            sender_task=sender_task,
            case_closed=await _case_closed(session, item.onboarding_case_uid),
        ):
            return False
        if await repo.reopen_for_outbox(item.uid, "dead-lettered again after a replay"):
            log.info(
                "staff_task_reopened",
                operation=operation,
                outbox_action_uid=str(item.uid),
                onboarding_case_uid=str(item.onboarding_case_uid),
            )
        return False
    if not setup:
        reason = _why_no_lead_task(
            connection_failure=connection_failure,
            modelled=modelled,
            sender_task=sender_task,
            case_closed=await _case_closed(session, item.onboarding_case_uid),
        )
        if reason is not None:
            log.info(
                "staff_task_not_raised",
                reason=reason,
                operation=operation,
                outbox_action_uid=str(item.uid),
                onboarding_case_uid=str(item.onboarding_case_uid),
            )
            return False
    if setup:
        title, what_to_do, completion_event = _STAFF_TASKS.get(operation, _STAFF_TASK_DEFAULT)
    else:
        title, what_to_do, completion_event = _LEAD_TASK
    try:
        await repo.create(
            item.onboarding_case_uid,
            title.format(operation=operation),
            role=STAFF_ROLE if setup else LEAD_ROLE,
            user_type=STAFF_USER_TYPE,
            context={
                "What failed": operation,
                "Why": error_type,
                "Attempts": item.retry_count + 1,
                "What to do": what_to_do,
            },
            step_instance_uid=item.workflow_step_instance_uid,
            outbox_action_uid=item.uid,
            completion_event_type=completion_event,
        )
    except LookupError:
        log.warning(
            "staff_task_not_raised",
            reason="onboarding_missing",
            outbox_action_uid=str(item.uid),
        )
        return False
    log.info(
        "staff_task_raised",
        operation=operation,
        outbox_action_uid=str(item.uid),
        onboarding_case_uid=str(item.onboarding_case_uid),
    )
    return True


async def _generations(session: AsyncSession, item: OutboxItem, kind: str) -> int:
    """How many ``kind`` events (``dead_letter``, ``replay_succeeded``) this row has raised. The
    dedupe key carries that count: a fixed key would silently drop the second dead letter and the
    second replay of a row."""
    count = await session.scalar(
        text("SELECT count(*) FROM runtime.event_inbox WHERE starts_with(dedupe_key, :k)"),
        {"k": f"executor:{item.uid}:{kind}"},
    )
    return int(count or 0)


def executor_made_task(item: OutboxItem, services: ExecutorServices | None) -> bool:
    """A task keyed on this row can only be the executor's own (a setup task or a Team Lead task),
    never one its sender made (``sender_owns_task``): only then may a replay close it."""
    return _is_setup(item) or not sender_owns_task(item, services)


async def _tell_replay_succeeded(
    session: AsyncSession, item: OutboxItem, services: ExecutorServices | None = None
) -> None:
    """An ``executor.replay.succeeded`` event, if this row had been dead-lettered before: it is a
    replay that worked. A row that failed and then succeeded on a retry never reached dead letter,
    raised no failure event, and so raises no success event."""
    dead = await _generations(session, item, "dead_letter")
    if dead == 0 or await _generations(session, item, "replay_succeeded") >= dead:
        return  # never dead-lettered, or this dead letter's replay was already reported
    # the executor's own task (setup or Team Lead) is closed; a sender's task (``create_task``,
    # a manual-mode person's task) is the real work and is left open
    if executor_made_task(item, services):
        await TaskRepository(session).resolve_for_outbox(
            item.uid, "The action was replayed and succeeded"
        )
    await _raise_event(
        session,
        item,
        REPLAY_SUCCEEDED_EVENT_TYPE,
        f"executor:{item.uid}:replay_succeeded:{dead}",
        f"{_action_name(item)} was replayed and succeeded",
        {"attempts": str(item.retry_count + 1)},
    )


async def _raise_event(
    session: AsyncSession,
    item: OutboxItem,
    event_type: str,
    dedupe_key: str,
    description: str,
    data: dict[str, str],
) -> None:
    """Put an executor event about this row in the inbox and signal the controller."""
    try:
        definition = await current_catalog().event_definition(event_type)
    except ConfigUnavailable:
        # the event is still raised: the controller finds it by its type, the definition is only a
        # link and the source label (the executor's own)
        log.warning(
            "event_definition_unavailable",
            category="domain_event",
            outcome="success",  # the event is still written: a degraded success
            event_type=event_type,
            outbox_action_uid=str(item.uid),
        )
        definition = None
    else:
        if definition is None:
            # the catalog answered and the type is not on the list (config.event_definition). The
            # door (``accept_event``) answers 422 to callers; the executor's own event is still
            # written (definition NULL, source "executor"): refusing it would leave the
            # controller never told and the case waiting. Flagged, never lost.
            log.warning(
                "executor_event_not_listed",
                category="domain_event",
                outcome="success",  # the event is still written: a degraded success
                event_type=event_type,
                outbox_action_uid=str(item.uid),
            )
    envelope = {
        "subject": {"onboarding_id": str(item.onboarding_case_uid)},
        "data": {"outbox_action_uid": str(item.uid), "action_type": item.action_type, **data},
    }
    inbox = await session.execute(
        text(
            "INSERT INTO runtime.event_inbox (created_by, updated_by, tenant_uid, dedupe_key, "
            "event_type, event_definition_uid, source, external_system, external_id, "
            "onboarding_case_uid, status, payload, description) VALUES (:sys, :sys, :t, :dk, "
            ":et, :def, :src, 'onboarding', :xi, :c, 'new', CAST(:p AS jsonb), :desc) "
            "ON CONFLICT (dedupe_key) DO NOTHING RETURNING uid"
        ),
        {
            "sys": SYSTEM,
            "t": item.tenant_uid,
            "dk": dedupe_key,
            "et": event_type,
            "def": definition.uid if definition else None,
            "src": definition.source_system if definition else "executor",
            "xi": str(item.onboarding_case_uid),
            "c": item.onboarding_case_uid,
            "p": json.dumps(envelope),
            "desc": description,
        },
    )
    inbox_uid = inbox.scalar_one_or_none()
    if inbox_uid is not None:
        await session.execute(
            text("SELECT pg_notify(:ch, :m)"), {"ch": INBOX_CHANNEL, "m": str(inbox_uid)}
        )


async def execute_one(
    sessions: Sessions,
    item: OutboxItem,
    factory: SenderFactory,
    services: ExecutorServices,
    send_timeout_seconds: float = DEFAULT_SEND_TIMEOUT_SECONDS,
) -> str:
    """Send one claimed row. Returns ``done``, ``failed`` or ``dead_letter``. A send that runs past
    ``send_timeout_seconds`` is a failed attempt. A sender that calls an outside system must pass
    the row's idempotency key, so the retry does not send twice (``ActionSender.send``): the
    adapter sender does; the invite, notice and credit senders are mocks that call nothing yet, so
    this is a requirement for their real versions, not something they do today."""
    began = time.monotonic()
    permanent = False
    async with sessions() as session:
        try:
            sender = factory.create(item.action_type, item.payload)
            async with asyncio.timeout(send_timeout_seconds):
                await sender.send(SendContext(session, item, services))
            await _mark_done(session, item.uid)
            await _tell_replay_succeeded(session, item, services)
            await session.commit()
        except Exception as exc:
            await session.rollback()
            permanent = isinstance(exc, PermanentFailure)
            # a failure that names its problems (ValidationFailed: codes, never values) is kept
            # and shown with them; any other by the type of the exception
            error_type = getattr(exc, "label", None) or type(exc).__name__
            # the give-up time runs from the FIRST outage of this run, never from the age of the
            # row: a row that waited for hours (a scheduled action) is not "out of time" at its
            # first outage
            note, count, outage_age = next_outage_note(error_type, item.last_error)
            if is_outage(exc) and outage_age < OUTAGE_GIVE_UP_SECONDS:
                count, delay = await _defer(sessions, item, error_type, note, count)
                log.warning(
                    "action_send_deferred",
                    category="job",
                    outcome="retry",
                    retry_count=item.retry_count,
                    outbox_action_uid=str(item.uid),
                    onboarding_case_uid=str(item.onboarding_case_uid),
                    action_type=item.action_type,
                    error_type=error_type,
                    attempts=item.retry_count,  # unchanged: an outage is not an attempt
                    outage_count=count,
                    retry_in_seconds=delay,
                )
                return "failed"
            # a failure after the give-up time keeps the note (the time of the first outage), so
            # the next outage counts too; any other failure ends the run (plain error type)
            outcome = await _record_failure(
                sessions,
                item,
                note if is_outage(exc) else error_type,
                permanent,
                services,
                vendor_failure=isinstance(exc, AdapterError | VendorFailure),
                connection_failure=is_connection_failure(exc),
            )
            dead = outcome == "dead_letter"
            if is_outage(exc):
                # gave up waiting out the outage: counted as an attempt from now on. ERROR only
                # when that attempt was the last one (dead_letter), else the row is tried again
                (log.error if dead else log.warning)(
                    "action_outage_gave_up",
                    category="job",
                    outcome="failure" if dead else "retry",
                    retry_count=item.retry_count,
                    outbox_action_uid=str(item.uid),
                    action_type=item.action_type,
                    error_type=error_type,
                    outage_age_seconds=round(outage_age),
                )
            # failed: it will be tried again (WARNING, processing carries on). dead_letter: no more
            # tries, it cannot go further (ERROR).
            (log.error if dead else log.warning)(
                "action_send_failed",
                category="job",
                outcome="failure" if dead else "retry",
                retry_count=item.retry_count,
                outbox_action_uid=str(item.uid),
                onboarding_case_uid=str(item.onboarding_case_uid),
                action_type=item.action_type,
                error_type=error_type,
                attempts=item.retry_count + 1,
                row_status=outcome,
                duration_ms=round((time.monotonic() - began) * 1000, 2),
                exc_info=not permanent,
            )
            return outcome
    log.info(
        "action_sent",
        category="job",
        outcome="success",
        retry_count=item.retry_count,
        outbox_action_uid=str(item.uid),
        onboarding_case_uid=str(item.onboarding_case_uid),
        action_type=item.action_type,
        attempts=item.retry_count + 1,
        duration_ms=round((time.monotonic() - began) * 1000, 2),
    )
    return "done"


async def scan_outbox(
    sessions: Sessions,
    factory: SenderFactory,
    services: ExecutorServices | None = None,
    *,
    worker: str | None = None,
    claim_timeout_seconds: int = DEFAULT_CLAIM_TIMEOUT_SECONDS,
    send_timeout_seconds: float = DEFAULT_SEND_TIMEOUT_SECONDS,
    limit: int | None = None,
) -> ScanResult:
    """Send every due row once, then return. ``limit`` stops after that many rows."""
    if claim_timeout_seconds < 2 * send_timeout_seconds:
        raise ValueError("the claim timeout must be at least twice the send timeout")
    result = ScanResult()
    name = worker or worker_name()
    services = services or ExecutorServices()
    operations = sorted(services.adapters.operations)
    types = [t.value for t in factory.types]
    tried: list[uuid.UUID] = []
    while limit is None or len(tried) < limit:
        async with sessions() as session:
            item = await claim_next(session, types, name, claim_timeout_seconds, tried, operations)
            await session.commit()
        if item is None:
            return result
        tried.append(item.uid)
        with log_context(
            onboarding_id=str(item.onboarding_case_uid), tenant_id=str(item.tenant_uid)
        ):
            outcome = await execute_one(sessions, item, factory, services, send_timeout_seconds)
        result.uids.append(item.uid)
        if outcome == "done":
            result.sent += 1
        elif outcome == "failed":
            result.retried += 1
        else:
            result.dead += 1
    return result
