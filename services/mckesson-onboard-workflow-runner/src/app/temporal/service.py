"""The Temporal side of the runner as one task: connect once, run the worker and the bridge."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable, Sequence
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.client import Client

from app.config import Settings
from app.runtime.inbox_signal import InboxSignal
from app.temporal.bridge import run_bridge
from app.temporal.client import connect
from app.temporal.worker import run_worker


async def run_temporal(
    settings: Settings,
    stop: asyncio.Event,
    sessions: async_sessionmaker[AsyncSession],
    activities: Sequence[Callable[..., Any]],
    on_client: Callable[[Client], None] | None = None,
) -> None:
    """Run until ``stop`` is set. The bridge listens on the inbox channel, so an event stored by
    the event door (or raised inside the runner) wakes its case's workflow."""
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
        await run_worker(settings, stop, client=client, activities=activities)
    finally:
        stop.set()
        signal.wake()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(bridge, 10)
        await signal.close()
