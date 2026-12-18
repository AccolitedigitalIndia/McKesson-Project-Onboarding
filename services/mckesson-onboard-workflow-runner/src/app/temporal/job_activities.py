"""The activity of a scheduled job: ``run_scheduled_job(job)`` runs one job of ``onboard_jobs``.

It calls the same ``run_job`` as ``python -m onboard_jobs run <name>``, so the run is recorded in
``onboard.job_run`` in both cases and the job code knows nothing about Temporal. The activity fails
(without a retry: the workflow allows one try) when the job fails, so the failed tick also shows in
the Temporal UI. Only the job's name goes in and counts come out; nothing about a user does
(ADR-0010).
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from mckesson_db.constants import JobStatus
from mckesson_logging import get_logger
from onboard_jobs.registry import JOBS
from onboard_jobs.runner import run_job
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio import activity
from temporalio.exceptions import ApplicationError

from app.temporal.models import RUN_JOB_ACTIVITY

log = get_logger(__name__)

Sessions = async_sessionmaker[AsyncSession]


class JobActivities:
    """The job activities, holding what they use (a session factory and the jobs' settings)."""

    def __init__(self, sessions: Sessions, env: Mapping[str, str] | None = None) -> None:
        self._sessions = sessions
        # the jobs read their settings (INACTIVE_USER_DAYS) from here: the worker's environment
        self._env = os.environ if env is None else env

    def all(self) -> Sequence[Callable[..., Any]]:
        return [self.run_scheduled_job]

    @activity.defn(name=RUN_JOB_ACTIVITY)
    async def run_scheduled_job(self, job: str) -> dict[str, int]:
        function = JOBS.get(job)
        if function is None:
            log.error("scheduled_job_unknown", job=job, outcome="refused")
            raise ApplicationError("job_unknown", type="JobUnknown", non_retryable=True)
        outcome = await run_job(self._sessions, job, function, self._env)
        if outcome.status is not JobStatus.SUCCEEDED:
            # recorded and logged by run_job; failing here makes the tick fail in Temporal too
            raise ApplicationError(
                "job_failed", outcome.error_type or "unknown", type="JobFailed", non_retryable=True
            )
        return dict(outcome.result or {})
