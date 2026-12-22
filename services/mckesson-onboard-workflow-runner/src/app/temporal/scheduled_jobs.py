"""The Temporal Schedules of the scheduled jobs (packages/python/mckesson-onboard-jobs).

A Schedule starts ``ScheduledJobWorkflow`` on a cron; the workflow runs the job through the
``run_scheduled_job`` activity. The runner makes sure each Schedule is as the settings say each time
its worker connects to Temporal (``ensure_job_schedules``), so a deployment needs no extra step.

* ``SCHEDULED_JOBS_ENABLED=true``: the Schedule exists. One that exists is brought up to date (cron,
  workflow, overlap rule) and keeps whatever was done to its state in the Temporal UI: a paused
  Schedule stays paused across restarts and deploys. Edits to its cron or action in the UI do not
  survive: the settings win.
* ``SCHEDULED_JOBS_ENABLED=false`` (set, not just missing): the Schedule is deleted if it exists
  (nothing is done when it does not), so the flag is a real off switch. Turning it on again
  creates a new one. With the flag **unset** no Schedule is touched and no call is made, so an
  environment that never had jobs (QA, prod) or a developer's runner sends nothing to Temporal.
  The Schedule id has no environment in it: each environment must have its own namespace, which
  it has (``TEMPORAL_NAMESPACE``).
* The flag is read when the worker connects: changing it takes a restart of the runner.
* A ``job-`` Schedule of a job that is no longer in the code is logged (``job_schedule_orphaned``)
  and left in place; delete it in the Temporal UI.
* ``SKIP`` overlap: a tick that finds the previous run still going is dropped.
* Each call to the server has a time limit, and a failure is logged and does not stop the worker:
  the cases come first. That is why this catches ``Exception``: a bug here must not keep the
  worker from starting (``CancelledError`` is not an ``Exception`` and still goes through).
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from datetime import timedelta

from mckesson_logging import get_logger
from temporalio.client import (
    Client,
    Schedule,
    ScheduleActionStartWorkflow,
    ScheduleAlreadyRunningError,
    ScheduleOverlapPolicy,
    SchedulePolicy,
    ScheduleSpec,
    ScheduleUpdate,
    ScheduleUpdateInput,
)
from temporalio.service import RPCError, RPCStatusCode

from app.config import Settings
from app.temporal.workflows import ScheduledJobWorkflow

log = get_logger(__name__)

TIME_ZONE = "UTC"
# A tick that could not start on time (the server or the worker was down) is still started if it is
# less than this late, and dropped after that. The server default is a year: after a three-day
# outage it would start the three missed days one after another.
CATCHUP_WINDOW = timedelta(hours=1)
# One call to the server (create, update or delete) may take this long: the worker waits for it.
SCHEDULE_CALL_TIMEOUT_SECONDS = 30.0


@dataclass(frozen=True)
class JobSchedule:
    """One job's Schedule: the job's name (a key of ``onboard_jobs.registry.JOBS``) and its cron."""

    job: str
    cron: str

    @property
    def schedule_id(self) -> str:
        return f"job-{self.job.replace('_', '-')}"


def all_job_schedules(settings: Settings) -> list[JobSchedule]:
    """Every Schedule this runner owns, switched on or not."""
    return [JobSchedule("inactive_users", settings.inactive_users_cron)]


def job_schedules(settings: Settings) -> list[JobSchedule]:
    """The Schedules that should exist: none unless scheduled jobs are switched on."""
    return all_job_schedules(settings) if settings.scheduled_jobs_enabled else []


def build_schedule(wanted: JobSchedule, settings: Settings) -> Schedule:
    return Schedule(
        action=ScheduleActionStartWorkflow(
            ScheduledJobWorkflow.run,
            wanted.job,
            id=wanted.schedule_id,
            task_queue=settings.temporal_task_queue,
        ),
        spec=ScheduleSpec(cron_expressions=[wanted.cron], time_zone_name=TIME_ZONE),
        policy=SchedulePolicy(overlap=ScheduleOverlapPolicy.SKIP, catchup_window=CATCHUP_WINDOW),
    )


async def _ensure(client: Client, wanted: JobSchedule, settings: Settings) -> str:
    """Create the Schedule, or update the one that exists. Returns ``created`` or ``updated``."""
    try:
        await client.create_schedule(wanted.schedule_id, build_schedule(wanted, settings))
        return "created"
    except ScheduleAlreadyRunningError:
        pass

    def update(current: ScheduleUpdateInput) -> ScheduleUpdate:
        # built here, not outside: the SDK may call this again after a conflicting update.
        # ``state`` (paused or not, the note, remaining actions) is a person's choice in the UI
        schedule = build_schedule(wanted, settings)
        schedule.state = current.description.schedule.state
        return ScheduleUpdate(schedule=schedule)

    await client.get_schedule_handle(wanted.schedule_id).update(update)
    return "updated"


async def _remove(client: Client, wanted: JobSchedule) -> str:
    """Delete the Schedule if it exists. Returns ``removed`` or ``absent``."""
    try:
        await client.get_schedule_handle(wanted.schedule_id).delete()
    except RPCError as error:
        if error.status == RPCStatusCode.NOT_FOUND:
            return "absent"
        raise
    return "removed"


async def _warn_about_orphans(client: Client, settings: Settings, timeout: float) -> None:
    """Log a ``job-`` Schedule that no job of this runner owns (a job removed from the code).

    It is only reported, never deleted: during a rolling deploy an older runner does not know a
    newer job, and deleting its Schedule would switch that job off. A person deletes it.
    """
    known = {schedule.schedule_id for schedule in all_job_schedules(settings)}
    try:
        async with asyncio.timeout(timeout):
            ids = [item.id async for item in await client.list_schedules()]
    except Exception:
        # listing needs the server's visibility store: not having it must not stop the worker
        log.warning("job_schedule_list_failed", outcome="failed", exc_info=True)
        return
    for schedule_id in sorted(ids):
        if schedule_id.startswith("job-") and schedule_id not in known:
            log.warning("job_schedule_orphaned", schedule_id=schedule_id, outcome="orphaned")


async def ensure_job_schedules(
    client: Client,
    settings: Settings,
    *,
    timeout: float = SCHEDULE_CALL_TIMEOUT_SECONDS,
) -> None:
    """Make every Schedule as the settings say. Never raises: a failure is logged.

    (A ``CancelledError`` is not an ``Exception`` and still goes through.)
    """
    wanted_now = {schedule.schedule_id for schedule in job_schedules(settings)}
    if wanted_now or settings.scheduled_jobs_remove_when_off:  # flag unset: send nothing
        await _warn_about_orphans(client, settings, timeout)
    for wanted in all_job_schedules(settings):
        if wanted.schedule_id not in wanted_now and not settings.scheduled_jobs_remove_when_off:
            continue  # off but not said so: leave whatever exists alone
        began = time.monotonic()
        try:
            async with asyncio.timeout(timeout):
                if wanted.schedule_id in wanted_now:
                    outcome = await _ensure(client, wanted, settings)
                else:
                    outcome = await _remove(client, wanted)
        except Exception:
            log.error(
                "job_schedule_failed",
                job=wanted.job,
                schedule_id=wanted.schedule_id,
                cron=wanted.cron,
                exc_info=True,
            )
            continue
        log.info(
            "job_schedule_ensured",
            job=wanted.job,
            schedule_id=wanted.schedule_id,
            cron=wanted.cron,
            outcome=outcome,
            duration_ms=round((time.monotonic() - began) * 1000, 2),
        )
