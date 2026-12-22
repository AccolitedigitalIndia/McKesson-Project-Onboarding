"""The Temporal side of the runner as one task: connect, run the worker and the bridge, retry."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable, Sequence
from typing import Any

from mckesson_logging import get_logger
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from app.config import Settings
from app.runtime.inbox_signal import InboxSignal
from app.temporal.bridge import run_bridge
from app.temporal.client import connect
from app.temporal.scheduled_jobs import ensure_job_schedules
from app.temporal.worker import run_worker

log = get_logger(__name__)

# How long to wait before trying again after the server was away or the worker failed.
RETRY_PAUSE_SECONDS = 5.0
MAX_RETRY_PAUSE_SECONDS = 60.0
# How long the worker and the bridge get to finish when an attempt ends (the app waits 30 s).
TEARDOWN_SECONDS = 10.0


async def run_temporal(
    settings: Settings,
    stop: asyncio.Event,
    sessions: async_sessionmaker[AsyncSession],
    activities: Sequence[Callable[..., Any]],
    on_client: Callable[[Client | None], None] | None = None,
    on_state: Callable[[bool], None] | None = None,
) -> None:
    """Run until ``stop`` is set, and keep running: a server that is away at start, or a worker that
    fails later, is logged (``temporal_unavailable``, ERROR) and tried again with a growing pause,
    so a Temporal outage is seen when it happens and ends by itself. The pause starts again at the
    first value once an attempt has got as far as a running worker. ``on_state`` is told whether the
    worker is up (shown by ``/ready``); ``on_client`` gets the client, and None when it is gone."""
    first_pause = RETRY_PAUSE_SECONDS
    pause = first_pause
    while not stop.is_set():
        started = asyncio.Event()
        try:
            await _run_once(settings, stop, sessions, activities, on_client, on_state, started)
            return
        except Exception:
            if started.is_set():
                pause = first_pause  # it ran: this is a new outage, not a longer one
            log.error("temporal_unavailable", retry_in_seconds=pause, exc_info=True)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), pause)
        pause = min(pause * 2, MAX_RETRY_PAUSE_SECONDS)


async def _run_once(
    settings: Settings,
    stop: asyncio.Event,
    sessions: async_sessionmaker[AsyncSession],
    activities: Sequence[Callable[..., Any]],
    on_client: Callable[[Client | None], None] | None,
    on_state: Callable[[bool], None] | None,
    started: asyncio.Event,
) -> None:
    """One attempt: connect, run the worker and the bridge, until ``stop`` (returns) or until
    either ends or fails (raises, so ``run_temporal`` tries again). They run under a stop flag of
    this attempt, so tearing one attempt down does not stop the next. ``started`` is set once the
    worker is running."""
    client = await connect(settings)
    await ensure_job_schedules(client, settings)  # never raises: a failure is logged
    signal = InboxSignal(settings.listen_dsn)
    attempt_stop = asyncio.Event()
    tasks: set[asyncio.Task[None]] = set()
    outer: asyncio.Task[Any] | None = None

    def worker_started() -> None:
        if attempt_stop.is_set():
            return  # the attempt is already being torn down: do not report up again
        started.set()
        if on_state is not None:
            on_state(True)

    try:
        if on_client is not None:
            on_client(client)  # for the routes that wake a case by hand (the dev move-time)
        await signal.start()
        bridge = asyncio.create_task(
            run_bridge(
                signal,
                client,
                settings,
                sessions,
                fallback_seconds=settings.fallback_scan_seconds,
                stop=attempt_stop,
                adopt_on_start=settings.temporal_adopt_on_start,
            ),
            name="temporal-bridge",
        )
        worker = asyncio.create_task(
            run_worker(
                settings,
                attempt_stop,
                client=client,
                activities=activities,
                on_started=worker_started,
            ),
            name="temporal-worker",
        )
        tasks = {bridge, worker}
        outer = asyncio.create_task(stop.wait(), name="temporal-stop")
        await asyncio.wait({bridge, worker, outer}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        # Stop both, give them a bounded time together, then cancel what is left. A cancel of this
        # task is not swallowed: it propagates after the cleanup.
        attempt_stop.set()
        signal.wake()
        if outer is not None:
            outer.cancel()
        try:
            if tasks:
                _done, pending = await asyncio.wait(tasks, timeout=TEARDOWN_SECONDS)
                for task in pending:
                    task.cancel()
                if pending:
                    await asyncio.wait(pending, timeout=TEARDOWN_SECONDS)
            with contextlib.suppress(Exception):
                await signal.close()
        finally:
            # only now: nothing can report "up" any more, and the client is dead
            if on_state is not None:
                on_state(False)
            if on_client is not None:
                on_client(None)
    if stop.is_set():
        return
    for task in tasks:  # the first to have ended while we were not stopping
        if task.done() and not task.cancelled() and task.exception() is not None:
            raise task.exception()  # type: ignore[misc]
    raise RuntimeError("the Temporal worker or bridge ended without being stopped")
