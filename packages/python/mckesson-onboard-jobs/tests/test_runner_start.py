"""A run that cannot even be started is raised to the caller (and logged), with no database."""

from __future__ import annotations

from collections.abc import Mapping

import pytest

from onboard_jobs.runner import JobContext, run_job


async def never(ctx: JobContext) -> Mapping[str, int]:
    raise AssertionError("the job must not run when its run could not be recorded")


async def test_a_failure_to_start_the_run_is_raised_and_the_job_does_not_run() -> None:
    def broken() -> object:
        raise ConnectionError("no database")

    with pytest.raises(ConnectionError):
        await run_job(broken, "job", never, {})  # type: ignore[arg-type]
