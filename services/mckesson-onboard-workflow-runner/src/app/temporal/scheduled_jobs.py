"""The Temporal Schedules of the scheduled jobs (packages/python/mckesson-onboard-jobs).

A Schedule starts ``ScheduledJobWorkflow`` on a cron; the workflow runs the job through the
``run_scheduled_job`` activity. The runner makes sure each Schedule exists when its worker starts
(``ensure_job_schedules``), so a deployment needs no extra step.

* A Schedule that exists is brought up to date (cron, workflow, overlap rule) and keeps whatever
  was done to it in the Temporal UI: a paused Schedule stays paused across restarts and deploys.
* ``SKIP`` overlap: a tick that finds the previous run still going is dropped, the same guarantee
  the job runner relies on to tell a cut-off run from a running one.
* Failing to create a Schedule is logged and does not stop the worker: the cases come first.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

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

from app.config import Settings
from app.temporal.workflows import ScheduledJobWorkflow

log = get_logger(__name__)

TIME_ZONE = "UTC"


@dataclass(frozen=True)
class JobSchedule:
    """One job's Schedule: the job's name (a key of ``onboard_jobs.registry.JOBS``) and its cron."""

    job: str
    cron: str

    @property
    def schedule_id(self) -> str:
        return f"job-{self.job.replace('_', '-')}"


def job_schedules(settings: Settings) -> list[JobSchedule]:
    """The Schedules this runner keeps: none unless scheduled jobs are switched on."""
    if not settings.scheduled_jobs_enabled:
        return []
    return [JobSchedule("inactive_users", settings.inactive_users_cron)]


def build_schedule(wanted: JobSchedule, settings: Settings) -> Schedule:
    return Schedule(
        action=ScheduleActionStartWorkflow(
            ScheduledJobWorkflow.run,
            wanted.job,
            id=wanted.schedule_id,
            task_queue=settings.temporal_task_queue,
        ),
        spec=ScheduleSpec(cron_expressions=[wanted.cron], time_zone_name=TIME_ZONE),
        policy=SchedulePolicy(overlap=ScheduleOverlapPolicy.SKIP),
    )


async def _ensure(client: Client, wanted: JobSchedule, settings: Settings) -> str:
    """Create the Schedule, or update the one that exists. Returns ``created`` or ``updated``."""
    schedule = build_schedule(wanted, settings)
    try:
        await client.create_schedule(wanted.schedule_id, schedule)
        return "created"
    except ScheduleAlreadyRunningError:
        pass

    def update(current: ScheduleUpdateInput) -> ScheduleUpdate:
        # keep ``state`` (paused or not, the note, remaining actions): a person's choice in the UI
        schedule.state = current.description.schedule.state
        return ScheduleUpdate(schedule=schedule)

    await client.get_schedule_handle(wanted.schedule_id).update(update)
    return "updated"


async def ensure_job_schedules(client: Client, settings: Settings) -> None:
    """Make every Schedule in ``job_schedules`` exist. Never raises: a failure is logged."""
    for wanted in job_schedules(settings):
        began = time.monotonic()
        try:
            outcome = await _ensure(client, wanted, settings)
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
