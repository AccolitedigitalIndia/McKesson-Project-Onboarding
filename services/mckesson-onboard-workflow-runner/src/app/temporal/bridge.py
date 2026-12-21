"""From the inbox to the workflows: wake the workflow of every case that has a new event.
(Each pass also gives the cases of a staff member who lost access back to the Team Lead:
``runtime/owner_release.py``.)

The event door stores an event and sends a signal (``pg_notify``, ``channels.py``). In Temporal
mode this bridge listens for that signal (``InboxSignal``) and calls ``wake_case`` for each case
that has an event the controller has not seen. It is also the **reconciler**: it does the same on
a timer and when it starts, so an event stored while the service was down, or a signal that was
lost, costs a delay and never an event.

The wake-up carries nothing (signal-with-start), so waking a case twice is harmless: the workflow
merges the wake-ups.
"""

from __future__ import annotations

import asyncio
import time
import uuid

from mckesson_logging import get_logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from app.config import Settings
from app.runtime.inbox_signal import InboxSignal
from app.runtime.owner_release import release_cases_of_lost_owners
from app.runtime.scheduled import (
    DEFAULT_ALERT_EVERY_SECONDS,
    DEFAULT_OVERDUE_GRACE_SECONDS,
    alert_overdue,
)
from app.temporal.client import load_labels, wake_case

log = get_logger(__name__)

Sessions = async_sessionmaker[AsyncSession]

# A burst of events for many cases is woken in slices, so one call never holds a long list
WAKE_PARALLELISM = 20


async def due_cases(sessions: Sessions) -> list[uuid.UUID]:
    """The cases that have a new event, the one that has waited longest first."""
    async with sessions() as session:
        rows = await session.execute(
            text(
                "SELECT onboarding_case_uid FROM runtime.event_inbox WHERE status = 'new' "
                "GROUP BY onboarding_case_uid ORDER BY min(received_at)"
            )
        )
        return [r[0] for r in rows]


async def open_cases(sessions: Sessions) -> list[uuid.UUID]:
    """Every case that is not over and not in the trash: the ones to adopt at cut-over."""
    async with sessions() as session:
        rows = await session.execute(
            text(
                "SELECT uid FROM runtime.onboarding_case "
                "WHERE status NOT IN ('cancelled', 'complete') AND trashed_at IS NULL "
                "ORDER BY started_at"
            )
        )
        return [r[0] for r in rows]


async def wake_due(
    client: Client, settings: Settings, sessions: Sessions, *, adopt: bool = False
) -> int:
    """Wake the workflow of every case with a new event. Returns how many were woken.

    A case that cannot be woken (the server is away) is logged and left for the next pass."""
    began = time.monotonic()
    cases = await (open_cases(sessions) if adopt else due_cases(sessions))
    woken = 0
    gate = asyncio.Semaphore(WAKE_PARALLELISM)

    async def one(case_uid: uuid.UUID) -> None:
        nonlocal woken
        async with gate:
            try:
                await wake_case(
                    client, settings, str(case_uid), await load_labels(sessions, str(case_uid))
                )
                woken += 1
            except Exception as exc:
                log.warning(
                    "workflow_wake_failed",
                    case_uid=str(case_uid),
                    error_type=type(exc).__name__,
                )

    await asyncio.gather(*(one(c) for c in cases))
    if cases:
        log.info(
            "cases_adopted" if adopt else "inbox_bridged",
            cases=len(cases),
            woken=woken,
            duration_ms=round((time.monotonic() - began) * 1000, 2),
        )
    return woken


async def _release_owners(sessions: Sessions) -> None:
    try:
        await release_cases_of_lost_owners(sessions)
    except Exception:
        log.exception("owner_release_failed")  # the next scan retries


async def run_bridge(
    signal: InboxSignal,
    client: Client,
    settings: Settings,
    sessions: Sessions,
    *,
    fallback_seconds: float,
    stop: asyncio.Event,
    adopt_on_start: bool = False,
    overdue_grace_seconds: float = DEFAULT_OVERDUE_GRACE_SECONDS,
    alert_every_seconds: float = DEFAULT_ALERT_EVERY_SECONDS,
    release_every_seconds: float | None = None,
) -> None:
    """Wake the due cases at start, on each signal and on the fallback timer, until ``stop``."""
    log.info("inbox_bridge_started", fallback_seconds=fallback_seconds)
    first = True
    last_alert: float | None = None
    last_release: float | None = None
    release_every = fallback_seconds if release_every_seconds is None else release_every_seconds
    release_task: asyncio.Task[None] | None = None
    while not stop.is_set():
        began = time.monotonic()
        try:
            await wake_due(client, settings, sessions, adopt=first and adopt_on_start)
            # The alert the old scheduler loop gave: a scheduled event still waiting well past its
            # time means its timer did not fire; a failed one is waiting for a person.
            if last_alert is None or began - last_alert >= alert_every_seconds:
                await alert_overdue(sessions, overdue_grace_seconds)
                last_alert = began
        except Exception:
            log.exception("inbox_bridge_failed")  # the database is away: the next pass retries
        # A case whose owner lost access goes back to the Team Lead (AC8). It asks the user-service
        # about every owner, which can take many seconds when the service is slow, so it is a task
        # of its own: waking the cases and the alert never wait for it. At most one runs at a time,
        # at the fallback interval and not on every event.
        if (release_task is None or release_task.done()) and (
            last_release is None or began - last_release >= release_every
        ):
            last_release = began
            release_task = asyncio.create_task(_release_owners(sessions))
        first = False
        await signal.wait(fallback_seconds)
    if release_task is not None and not release_task.done():
        release_task.cancel()  # best effort: an unfinished release rolls back and runs next time
        await asyncio.gather(release_task, return_exceptions=True)
    log.info("inbox_bridge_stopped")
