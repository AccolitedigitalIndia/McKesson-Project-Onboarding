"""Events with no case and cases with no start event: the checks that run on the bridge's timer.

* **An event that came before its case** is parked in the inbox (``onboarding_case_uid`` is NULL,
  ``status = new``). The event that creates the case links it (``IntakeRepository.
  link_parked_events``). One whose case never comes is expired here after
  ``pending_event_max_age_seconds``: marked ``ignored`` with ``last_error = no_case_expired``, kept
  as a record, logged at ERROR with its id and type only (never the payload), and shown in the
  console inbox. It has no case, so it cannot get a task.
* **A case with no start event** (the case exists, no event followed) is logged as before
  (``onboarding_cases_without_start_event``); with ``orphan_case_action = task`` it also gets one
  task for ``orphan_case_task_role`` of its owning tenant: never a second while one is open, and
  not again before ``orphan_case_age_seconds`` have passed since the last.

The four settings are foundation-scope ``config.config_parameter`` rows, read on every pass, so a
change applies at once. A missing or unusable one gives its default and a warning, so a bad value
never stops the check.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass

from mckesson_logging import get_logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.repository.intake import SYSTEM
from app.repository.parameters import foundation_choice, foundation_number, foundation_text
from app.repository.tasks import TaskRepository
from app.runtime.scheduled import alert_orphan_cases

log = get_logger(__name__)

Sessions = async_sessionmaker[AsyncSession]

PENDING_MAX_AGE_KEY = "pending_event_max_age_seconds"
ORPHAN_AGE_KEY = "orphan_case_age_seconds"
ORPHAN_ACTION_KEY = "orphan_case_action"
ORPHAN_ROLE_KEY = "orphan_case_task_role"

DEFAULT_PENDING_MAX_AGE_SECONDS = 86400.0  # 24 hours
ORPHAN_ACTIONS = ("log", "task")
DEFAULT_ORPHAN_ACTION = "log"
DEFAULT_ORPHAN_ROLE = "onboarding.team_lead"
EXPIRED_REASON = "no_case_expired"
ORPHAN_TASK_TITLE = "This case has no start event"
ORPHAN_TASK_BATCH = 50
STAFF_USER_TYPE = "internal"


@dataclass(frozen=True)
class ExpiredEvent:
    inbox_uid: uuid.UUID
    event_type: str


async def expire_parked_events(sessions: Sessions, max_age_seconds: float) -> list[ExpiredEvent]:
    """Expire the events that have waited longer than ``max_age_seconds`` for a case."""
    async with sessions() as session:
        rows = (
            await session.execute(
                text(
                    "UPDATE runtime.event_inbox SET status = 'ignored', last_error = :r, "
                    "processed_at = now(), updated_by = :sys "
                    "WHERE status = 'new' AND onboarding_case_uid IS NULL "
                    "AND received_at < now() - make_interval(secs => :age) "
                    "RETURNING uid, event_type"
                ),
                {"r": EXPIRED_REASON, "sys": SYSTEM, "age": max_age_seconds},
            )
        ).all()
        await session.commit()
    expired = [ExpiredEvent(r[0], r[1]) for r in rows]
    for event in expired:
        log.error(
            "pending_event_expired",
            category="domain_event",
            outcome="failure",
            event_type=event.event_type,
            inbox_uid=str(event.inbox_uid),
            older_than_seconds=max_age_seconds,
            reason=EXPIRED_REASON,
        )
    return expired


_ORPHANS_WITHOUT_TASK = """
    SELECT c.uid FROM runtime.onboarding_case c
    WHERE c.created_at < now() - make_interval(secs => :age)
      AND c.status NOT IN ('cancelled', 'complete') AND c.trashed_at IS NULL
      AND NOT EXISTS (
        SELECT 1 FROM runtime.event_inbox i
        WHERE i.onboarding_case_uid = c.uid AND i.status <> 'ignored'
      )
      AND NOT EXISTS (
        SELECT 1 FROM runtime.task t
        WHERE t.onboarding_case_uid = c.uid AND t.title = :title
          AND (
            t.status IN ('open', 'in_progress')
            OR t.created_at > now() - make_interval(secs => :age)
          )
      )
    ORDER BY c.created_at, c.uid
    LIMIT :batch
"""


async def raise_orphan_tasks(sessions: Sessions, age_seconds: float, role: str) -> int:
    """One task for the role of each case with no start event that has none open. Returns how many
    were raised. The task names no customer data: the case is what it is about."""
    raised = 0
    async with sessions() as session:
        cases = [
            r[0]
            for r in await session.execute(
                text(_ORPHANS_WITHOUT_TASK),
                {"age": age_seconds, "title": ORPHAN_TASK_TITLE, "batch": ORPHAN_TASK_BATCH},
            )
        ]
        repo = TaskRepository(session)
        for case_uid in cases:
            try:
                await repo.create(
                    case_uid,
                    ORPHAN_TASK_TITLE,
                    role=role,
                    user_type=STAFF_USER_TYPE,
                    context={
                        "What happened": "The case exists but its start event never arrived",
                        "What to do": (
                            "Close this task to wait another round, or cancel the case "
                            "if it is not wanted"
                        ),
                    },
                )
            except LookupError:
                log.warning("orphan_case_task_skipped", onboarding_case_uid=str(case_uid))
                continue
            raised += 1
            log.info(
                "orphan_case_task_raised",
                category="business",
                outcome="success",
                onboarding_case_uid=str(case_uid),
                for_role=role,
            )
        await session.commit()
    return raised


async def check_no_case(sessions: Sessions, default_orphan_age_seconds: float) -> None:
    """The checks of this module, with their settings read now. Called by the bridge's timer."""
    began = time.monotonic()
    pending_age = await foundation_number(PENDING_MAX_AGE_KEY, DEFAULT_PENDING_MAX_AGE_SECONDS)
    orphan_age = await foundation_number(ORPHAN_AGE_KEY, default_orphan_age_seconds)
    action = await foundation_choice(ORPHAN_ACTION_KEY, ORPHAN_ACTIONS, DEFAULT_ORPHAN_ACTION)
    expired = await expire_parked_events(sessions, pending_age)
    await alert_orphan_cases(sessions, orphan_age)
    raised = 0
    if action == "task":
        role = await foundation_text(ORPHAN_ROLE_KEY, DEFAULT_ORPHAN_ROLE)
        raised = await raise_orphan_tasks(sessions, orphan_age, role)
    if expired or raised:
        log.info(
            "no_case_checked",
            expired_events=len(expired),
            orphan_tasks_raised=raised,
            duration_ms=round((time.monotonic() - began) * 1000, 2),
        )
