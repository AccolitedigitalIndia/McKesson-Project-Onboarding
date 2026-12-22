"""Run one job and record the run in ``onboard.job_run``.

The runner knows nothing about what a job does and nothing about what starts it. A job is a plain
async function that gets a ``JobContext`` and returns counts. Two callers: the workflow runner's
Temporal activity ``run_scheduled_job`` (started by a Temporal Schedule) and the command line
(``python -m onboard_jobs run <name>``, for a run by hand).

A run is written when it starts and closed when it ends. A job that raises is recorded as failed
(the exception class only; the trace goes to the log) and the next scheduled run starts normally.
A run that is cancelled (the activity timed out or the worker is stopping) is recorded as failed
with ``error_type = 'cancelled'`` and the cancellation goes on. If closing a run that failed or was
cancelled itself fails, that is logged (``job_run_unrecorded``) and the caller still sees the
original failure or cancellation, not the database error. A run that succeeded and cannot be closed
raises: the caller must not report success for a run that is not recorded.

A run found still ``running`` at the next start that began more than ``STALE_AFTER`` ago was cut
off (a killed pod): it is closed as failed with ``error_type = 'abandoned'``. A younger one may be
alive (a run by hand next to a scheduled one) and is left alone: both then run, as no lock keeps a
second run out. That is right for a job that only reports (each run writes its own rows); a job
that is not safe to run twice at once needs its own lock. Closing a run only changes a row
that is still ``running``, so a run that was closed as abandoned and then finishes late does not
overwrite that: it logs ``job_run_lost``.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from mckesson_db.constants import JobStatus
from mckesson_db.models import JobRun
from mckesson_logging import get_logger
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

log = get_logger(__name__)

SessionFactory = async_sessionmaker[AsyncSession]
Clock = Callable[[], datetime]

ABANDONED = "abandoned"
CANCELLED = "cancelled"
# A run still ``running`` after this long was cut off. It must be longer than the longest a run can
# last (the Temporal activity gives a job 14 minutes).
STALE_AFTER = timedelta(hours=1)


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
            .where(
                JobRun.job_name == name,
                JobRun.status == JobStatus.RUNNING,
                JobRun.started_at < now - STALE_AFTER,
            )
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
    name: str,
    run_uid: uuid.UUID,
    *,
    status: JobStatus,
    finished_at: datetime,
    error_type: str | None = None,
    result: Mapping[str, int] | None = None,
) -> bool:
    """Close the run. Only a row that is still ``running`` changes; returns whether one did."""
    try:
        async with factory() as db:
            closed = await db.execute(
                update(JobRun)
                .where(JobRun.uid == run_uid, JobRun.status == JobStatus.RUNNING)
                .values(
                    status=status,
                    finished_at=finished_at,
                    error_type=error_type,
                    result=dict(result) if result is not None else None,
                )
                .returning(JobRun.uid)
            )
            changed = closed.first() is not None
            await db.commit()
    except Exception:
        # the job may have written its rows already: say which run could not be closed
        log.exception("job_run_unrecorded", job=name, run_id=str(run_uid), outcome="unrecorded")
        raise
    if not changed:
        log.warning("job_run_lost", job=name, run_id=str(run_uid), outcome="lost")
    return changed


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
    try:
        run_uid = await _start(factory, name, now)
    except Exception:
        log.exception("job_run_start_failed", job=name, outcome="failed")
        raise
    log.info("job_run_started", job=name, run_id=str(run_uid), outcome="started")
    try:
        result = await job(JobContext(factory=factory, run_uid=run_uid, now=now, env=env))
    except asyncio.CancelledError:
        # the activity timed out or the worker is stopping: close the row (shielded, this task is
        # being cancelled) and let the cancellation go on. A second cancel while it is closing
        # leaves the update to finish by itself, or not at all if the loop ends: the row then stays
        # 'running' until the next start closes it as abandoned.
        log.warning(
            "job_run_cancelled", job=name, run_id=str(run_uid), duration_ms=_ms(started),
            outcome="cancelled",
        )  # fmt: skip
        try:
            await asyncio.shield(
                _finish(
                    factory,
                    name,
                    run_uid,
                    status=JobStatus.FAILED,
                    finished_at=clock(),
                    error_type=CANCELLED,
                )  # fmt: skip
            )
        except Exception:
            pass  # _finish logged job_run_unrecorded; the cancellation must still go on
        raise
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
        try:
            await _finish(
                factory, name, run_uid,
                status=JobStatus.FAILED, finished_at=clock(), error_type=error_type,
            )  # fmt: skip
        except Exception:
            pass  # _finish logged job_run_unrecorded; the job's own error is what the caller gets
        return RunOutcome(run_uid, JobStatus.FAILED, error_type=error_type)
    # shielded: if the budget runs out or the worker stops during this last update, a run that
    # finished is still recorded as finished (the update goes on without us)
    try:
        await asyncio.shield(
            _finish(
                factory,
                name,
                run_uid,
                status=JobStatus.SUCCEEDED,
                finished_at=clock(),
                result=result,
            )
        )
    except asyncio.CancelledError:
        # cancelled while closing a run that had finished: the update goes on and the row ends
        # 'succeeded'; say so, because the caller sees a cancellation
        log.warning(
            "job_run_succeeded_late", job=name, run_id=str(run_uid), counts=dict(result),
            duration_ms=_ms(started), outcome="ok_cancelled_late",
        )  # fmt: skip
        raise
    # the counts go under one key: a job's own key must never clash with a log field
    log.info(
        "job_run_succeeded",
        job=name,
        run_id=str(run_uid),
        duration_ms=_ms(started),
        outcome="ok",
        counts=dict(result),
    )
    return RunOutcome(run_uid, JobStatus.SUCCEEDED, result=result)
