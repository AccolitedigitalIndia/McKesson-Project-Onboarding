"""The activity of a scheduled job: ``run_scheduled_job(job)`` runs one job of ``onboard_jobs``.

It calls the same ``run_job`` as ``python -m onboard_jobs run <name>``, so the run is recorded in
``onboard.job_run`` in both cases and the job code knows nothing about Temporal. The activity fails
(without a retry: the workflow allows one try) when the job fails, so the failed tick also shows in
the Temporal UI. Only the job's name goes in and counts come out; nothing about a user does
(ADR-0010).

The job gets ``budget_seconds``; after that it is cancelled, which records the run as failed
(``cancelled``) before the activity fails with ``JobTimeout``. The budget is shorter than the
workflow's limit on the activity because a Python activity without a heartbeat keeps running after
that limit has passed: without it a slow run would still be writing when the next tick starts.
"""

from __future__ import annotations

import asyncio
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

from app.temporal.models import JOB_BUDGET_SECONDS, RUN_JOB_ACTIVITY

log = get_logger(__name__)

Sessions = async_sessionmaker[AsyncSession]


class JobActivities:
    """The job activities, holding what they use (a session factory and the jobs' settings)."""

    def __init__(
        self,
        sessions: Sessions,
        env: Mapping[str, str] | None = None,
        *,
        budget_seconds: float = JOB_BUDGET_SECONDS,
        enabled: bool = True,
    ) -> None:
        self._sessions = sessions
        # registered on every runner, so a tick that reaches one where jobs are off fails with a
        # clear error (and no run row) instead of "activity not registered"
        self._enabled = enabled
        # the jobs read their settings (INACTIVE_USER_DAYS) from here: the worker's environment.
        # ``os.environ`` is kept by reference on purpose, so it is read when a job runs.
        self._env = os.environ if env is None else env
        self._budget = budget_seconds

    def all(self) -> Sequence[Callable[..., Any]]:
        return [self.run_scheduled_job]

    @activity.defn(name=RUN_JOB_ACTIVITY)
    async def run_scheduled_job(self, job: str) -> dict[str, int]:
        if not self._enabled:
            log.error("scheduled_job_refused", job=job, reason="jobs_off", outcome="refused")
            raise ApplicationError("jobs_off", type="JobsOff", non_retryable=True)
        function = JOBS.get(job)
        if function is None:
            log.error("scheduled_job_unknown", job=job, outcome="refused")
            raise ApplicationError("job_unknown", type="JobUnknown", non_retryable=True)
        budget = asyncio.timeout(self._budget)
        try:
            async with budget:
                outcome = await run_job(self._sessions, job, function, self._env)
        except TimeoutError:
            if not budget.expired():
                raise  # a timeout of the database or a call, not of the budget: say what it was
            # run_job has recorded the run as failed (cancelled) while it was being cancelled
            log.error("scheduled_job_timed_out", job=job, budget_seconds=self._budget)
            raise ApplicationError("job_timeout", type="JobTimeout", non_retryable=True) from None
        if outcome.status is not JobStatus.SUCCEEDED:
            # recorded and logged by run_job; failing here makes the tick fail in Temporal too
            raise ApplicationError(
                "job_failed", outcome.error_type or "unknown", type="JobFailed", non_retryable=True
            )
        return dict(outcome.result or {})
