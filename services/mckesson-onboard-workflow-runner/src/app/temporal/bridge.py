"""From the inbox to the workflows: wake the workflow of every case that has a new event.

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
from app.temporal.client import wake_case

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


async def wake_due(client: Client, settings: Settings, sessions: Sessions) -> int:
    """Wake the workflow of every case with a new event. Returns how many were woken.

    A case that cannot be woken (the server is away) is logged and left for the next pass."""
    began = time.monotonic()
    cases = await due_cases(sessions)
    woken = 0
    gate = asyncio.Semaphore(WAKE_PARALLELISM)

    async def one(case_uid: uuid.UUID) -> None:
        nonlocal woken
        async with gate:
            try:
                await wake_case(client, settings, str(case_uid))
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
            "inbox_bridged",
            cases=len(cases),
            woken=woken,
            duration_ms=round((time.monotonic() - began) * 1000, 2),
        )
    return woken


async def run_bridge(
    signal: InboxSignal,
    client: Client,
    settings: Settings,
    sessions: Sessions,
    *,
    fallback_seconds: float,
    stop: asyncio.Event,
) -> None:
    """Wake the due cases at start, on each signal and on the fallback timer, until ``stop``."""
    log.info("inbox_bridge_started", fallback_seconds=fallback_seconds)
    while not stop.is_set():
        try:
            await wake_due(client, settings, sessions)
        except Exception:
            log.exception("inbox_bridge_failed")  # the database is away: the next pass retries
        await signal.wait(fallback_seconds)
    log.info("inbox_bridge_stopped")
