"""Run one job and record the run in ``onboard.job_run``.

The runner knows nothing about what a job does and nothing about what starts it. A job is a plain
async function that gets a ``JobContext`` and returns counts. Two callers: the workflow runner's
Temporal activity ``run_scheduled_job`` (started by a Temporal Schedule) and the command line
(``python -m onboard_jobs run <name>``, for a run by hand).

A run is written when it starts and closed when it ends. A job that raises is recorded as failed
(the exception class only; the trace goes to the log) and the next scheduled run starts normally.
A run found still ``running`` at the next start was cut off (a killed pod): it is closed as failed
with ``error_type = 'abandoned'``. That is safe because the schedule never runs a job twice at once
(the Temporal Schedule's overlap policy is ``SKIP``); a caller that can overlap runs, such as a run
by hand during a scheduled one, would close the other's row as abandoned.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

from mckesson_db.constants import JobStatus
from mckesson_db.models import JobRun
from mckesson_logging import get_logger
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

log = get_logger(__name__)

SessionFactory = async_sessionmaker[AsyncSession]
Clock = Callable[[], datetime]

ABANDONED = "abandoned"


@dataclass(frozen=True)
class JobContext:
    """What a job gets: a way to open sessions, its run id, the start time and the settings.

    ``now`` is the moment the run started: a job counts ages against it, so one run uses one clock.
    """

    factory: SessionFactory
    run_uid: uuid.UUID
    now: datetime
    env: Mapping[str, str]


Job = Callable[[JobContext], Awaitable[Mapping[str, int]]]


@dataclass(frozen=True)
class RunOutcome:
    run_uid: uuid.UUID
    status: JobStatus
    result: Mapping[str, int] | None = None
    error_type: str | None = None


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _ms(started: float) -> float:
    return round((time.monotonic() - started) * 1000, 2)


async def _start(factory: SessionFactory, name: str, now: datetime) -> uuid.UUID:
    async with factory() as db:
        cut_off = await db.execute(
            update(JobRun)
            .where(JobRun.job_name == name, JobRun.status == JobStatus.RUNNING)
            .values(status=JobStatus.FAILED, finished_at=now, error_type=ABANDONED)
            .returning(JobRun.uid)
        )
        abandoned = len(cut_off.all())
        run = JobRun(job_name=name, status=JobStatus.RUNNING, started_at=now)
        db.add(run)
        await db.flush()
        run_uid = run.uid
        await db.commit()
    if abandoned:
        log.warning("job_run_abandoned", job=name, count=abandoned, outcome="abandoned")
    return run_uid


async def _finish(
    factory: SessionFactory,
    run_uid: uuid.UUID,
    *,
    status: JobStatus,
    finished_at: datetime,
    error_type: str | None = None,
    result: Mapping[str, int] | None = None,
) -> None:
    async with factory() as db:
        await db.execute(
            update(JobRun)
            .where(JobRun.uid == run_uid)
            .values(
                status=status,
                finished_at=finished_at,
                error_type=error_type,
                result=dict(result) if result is not None else None,
            )
        )
        await db.commit()


async def run_job(
    factory: SessionFactory,
    name: str,
    job: Job,
    env: Mapping[str, str],
    *,
    clock: Clock = _utc_now,
) -> RunOutcome:
    """Run ``job``, record the run, and return how it ended. Never raises for a failing job."""
    started = time.monotonic()
    now = clock()
    run_uid = await _start(factory, name, now)
    log.info("job_run_started", job=name, run_id=str(run_uid), outcome="started")
    try:
        result = await job(JobContext(factory=factory, run_uid=run_uid, now=now, env=env))
    except Exception as error:  # a scheduled job: record it and fail the run, never swallow it
        error_type = type(error).__name__
        log.exception(
            "job_run_failed",
            job=name,
            run_id=str(run_uid),
            error_type=error_type,
            duration_ms=_ms(started),
            outcome="failed",
        )
        await _finish(
            factory, run_uid, status=JobStatus.FAILED, finished_at=clock(), error_type=error_type
        )
        return RunOutcome(run_uid, JobStatus.FAILED, error_type=error_type)
    await _finish(factory, run_uid, status=JobStatus.SUCCEEDED, finished_at=clock(), result=result)
    log.info(
        "job_run_succeeded",
        job=name,
        run_id=str(run_uid),
        duration_ms=_ms(started),
        outcome="ok",
        **result,
    )
    return RunOutcome(run_uid, JobStatus.SUCCEEDED, result=result)
