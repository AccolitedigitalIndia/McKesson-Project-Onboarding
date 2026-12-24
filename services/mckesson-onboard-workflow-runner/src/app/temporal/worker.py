"""The Temporal worker: runs the workflows and activities of the runner.

It runs inside the runner process when ``WORKER_TEMPORAL_ENABLED=true`` (see ``app.main``), like
the consumer, the executor and the scheduler. ``python -m app.temporal.worker`` runs it on its own.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Sequence
from typing import Any

from mckesson_logging import configure_logging, get_logger
from temporalio.client import Client
from temporalio.worker import Worker

from app.config import Settings, get_settings
from app.temporal.activities import say_hello
from app.temporal.client import connect
from app.temporal.workflows import HelloWorkflow, OnboardingWorkflow, ScheduledJobWorkflow

log = get_logger(__name__)


def build_worker(
    client: Client,
    settings: Settings,
    activities: Sequence[Callable[..., Any]] | None = None,
) -> Worker:
    """The worker. ``activities`` replaces the default list (the tests register fakes under the
    real names; evaluate_and_apply and execute_action arrive in phase 1, part B). At most
    ``temporal_max_concurrent_activities`` activities run at once: the rest wait on the queue."""
    return Worker(
        client,
        task_queue=settings.temporal_task_queue,
        workflows=[HelloWorkflow, OnboardingWorkflow, ScheduledJobWorkflow],
        activities=list(activities) if activities is not None else [say_hello],
        max_concurrent_activities=settings.temporal_max_concurrent_activities,
    )


async def run_worker(
    settings: Settings,
    stop: asyncio.Event,
    client: Client | None = None,
    activities: Sequence[Callable[..., Any]] | None = None,
    on_started: Callable[[], None] | None = None,
) -> None:
    """Connect, run the worker until ``stop`` is set, then shut it down (running activities are
    given time to finish). A failure to connect ends the task with the error: the caller logs it."""
    if client is None:
        try:
            client = await connect(settings)
        except Exception:
            # no server to talk to: say so now, not only when the app stops
            log.error(
                "temporal_connect_failed", namespace=settings.temporal_namespace, exc_info=True
            )
            raise
    worker = build_worker(client, settings, activities)
    async with worker:
        log.info(
            "temporal_worker_started",
            namespace=settings.temporal_namespace,
            task_queue=settings.temporal_task_queue,
            max_concurrent_activities=settings.temporal_max_concurrent_activities,
        )
        if on_started is not None:
            on_started()
        # a fatal worker error cancels this task and is raised out of the ``async with``
        await stop.wait()
    log.info("temporal_worker_stopped", task_queue=settings.temporal_task_queue)


async def _main() -> None:
    stop = asyncio.Event()
    await run_worker(get_settings(), stop)


if __name__ == "__main__":
    configure_logging()
    asyncio.run(_main())
