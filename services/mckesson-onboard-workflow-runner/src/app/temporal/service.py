"""The Temporal side of the runner as one task: connect once, run the worker and the bridge."""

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
from app.temporal.worker import run_worker

log = get_logger(__name__)

# How long to wait before trying again after the server was away or the worker failed.
RETRY_PAUSE_SECONDS = 5.0
MAX_RETRY_PAUSE_SECONDS = 60.0


async def run_temporal(
    settings: Settings,
    stop: asyncio.Event,
    sessions: async_sessionmaker[AsyncSession],
    activities: Sequence[Callable[..., Any]],
    on_client: Callable[[Client], None] | None = None,
    on_state: Callable[[bool], None] | None = None,
) -> None:
    """Run until ``stop`` is set, and keep running: a server that is away at start, or a worker that
    fails later, is logged (``temporal_unavailable``, ERROR) and tried again with a growing pause,
    so a Temporal outage is seen when it happens and ends by itself. ``on_state`` is told whether
    the worker is up (shown by ``/ready``)."""
    pause = RETRY_PAUSE_SECONDS
    while not stop.is_set():
        try:
            await _run_once(settings, stop, sessions, activities, on_client, on_state)
            return
        except Exception:
            if on_state is not None:
                on_state(False)
            log.error("temporal_unavailable", retry_in_seconds=pause, exc_info=True)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(stop.wait(), pause)
        pause = min(pause * 2, MAX_RETRY_PAUSE_SECONDS)


async def _run_once(
    settings: Settings,
    stop: asyncio.Event,
    sessions: async_sessionmaker[AsyncSession],
    activities: Sequence[Callable[..., Any]],
    on_client: Callable[[Client], None] | None,
    on_state: Callable[[bool], None] | None,
) -> None:
    """One connection: the worker and the bridge, until ``stop`` or a failure."""
    client = await connect(settings)
    if on_client is not None:
        on_client(client)  # for the routes that wake a case by hand (the dev move-time)
    signal = InboxSignal(settings.listen_dsn)
    await signal.start()
    bridge = asyncio.create_task(
        run_bridge(
            signal,
            client,
            settings,
            sessions,
            fallback_seconds=settings.fallback_scan_seconds,
            stop=stop,
            adopt_on_start=settings.temporal_adopt_on_start,
        ),
        name="temporal-bridge",
    )
    try:
        if on_state is not None:
            on_state(True)
        await run_worker(settings, stop, client=client, activities=activities)
    finally:
        if on_state is not None:
            on_state(False)
        stop.set()
        signal.wake()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(bridge, 10)
        await signal.close()
