"""AC1 and AC2: a run is recorded once, and a failure is recorded and does not stop the next run.

Needs ``TEST_DATABASE_URL``: a THROWAWAY database (its name must contain "test"), wiped and rebuilt
with the real migrations of ``packages/python/mckesson-onboard-db``.

    docker run -d --name jobs-test-db -e POSTGRES_PASSWORD=postgres \\
        -e POSTGRES_DB=jobs_test -p 5442:5432 postgres:16
    TEST_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:5442/jobs_test pytest itests
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from datetime import UTC, datetime, timedelta

import pytest
from mckesson_db.constants import JobStatus
from mckesson_db.models import JobRun
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from onboard_jobs.runner import ABANDONED, CANCELLED, JobContext, run_job

pytestmark = pytest.mark.integration

Factory = async_sessionmaker[AsyncSession]
T0 = datetime(2026, 12, 18, 2, 0, tzinfo=UTC)


def clock() -> datetime:
    return T0


async def counted(ctx: JobContext) -> Mapping[str, int]:
    return {"listed": 3}


async def broken(ctx: JobContext) -> Mapping[str, int]:
    raise RuntimeError("bob@example.com could not be read")  # a message that must not be stored


async def runs(factory: Factory, name: str) -> list[JobRun]:
    async with factory() as db:
        rows = await db.scalars(
            select(JobRun).where(JobRun.job_name == name).order_by(JobRun.started_at, JobRun.uid)
        )
        return list(rows)


async def test_a_run_is_recorded_once_with_its_result(factory: Factory) -> None:
    outcome = await run_job(factory, "counted", counted, {}, clock=clock)

    (run,) = await runs(factory, "counted")
    assert outcome.status is JobStatus.SUCCEEDED and outcome.run_uid == run.uid
    assert run.status == "succeeded"
    assert run.started_at == T0 and run.finished_at == T0
    assert run.result == {"listed": 3}
    assert run.error_type is None


async def test_a_failed_job_is_recorded_without_its_message(factory: Factory) -> None:
    outcome = await run_job(factory, "broken", broken, {}, clock=clock)

    (run,) = await runs(factory, "broken")
    assert outcome.status is JobStatus.FAILED and outcome.error_type == "RuntimeError"
    assert run.status == "failed" and run.finished_at == T0
    assert run.error_type == "RuntimeError"  # the class only: the message could hold personal data
    assert run.result is None
    async with factory() as db:  # SQL NULL, not the JSON value null
        assert await db.scalar(
            text("SELECT result IS NULL FROM onboard.job_run WHERE uid = :u"), {"u": run.uid}
        )


async def test_a_failure_does_not_stop_the_next_run(factory: Factory) -> None:
    # the second run starts a day later: with the same start time the order of the two rows would
    # depend on their random uids
    await run_job(factory, "job", broken, {}, clock=clock)
    await run_job(factory, "job", counted, {}, clock=lambda: T0 + timedelta(days=1))

    first, second = await runs(factory, "job")
    assert (first.status, second.status) == ("failed", "succeeded")


async def test_a_run_that_was_cut_off_is_closed_as_abandoned(factory: Factory) -> None:
    async with factory() as db:
        await db.execute(
            text(
                "INSERT INTO onboard.job_run (job_name, status, started_at) "
                "VALUES ('job', 'running', :started)"
            ),
            {"started": T0 - timedelta(days=1)},
        )
        await db.commit()

    await run_job(factory, "job", counted, {}, clock=clock)

    cut_off, fresh = await runs(factory, "job")
    assert (cut_off.status, cut_off.error_type) == ("failed", ABANDONED)
    assert cut_off.finished_at == T0
    assert fresh.status == "succeeded"


async def test_another_jobs_running_row_is_left_alone(factory: Factory) -> None:
    async with factory() as db:
        await db.execute(
            text("INSERT INTO onboard.job_run (job_name, status) VALUES ('other', 'running')")
        )
        await db.commit()

    await run_job(factory, "job", counted, {}, clock=clock)

    (other,) = await runs(factory, "other")
    assert other.status == "running" and other.finished_at is None


async def test_a_run_that_is_still_young_is_not_taken_for_dead(factory: Factory) -> None:
    # a run by hand next to a scheduled one: the other row may be alive, so it is left alone
    async with factory() as db:
        await db.execute(
            text(
                "INSERT INTO onboard.job_run (job_name, status, started_at) "
                "VALUES ('job', 'running', :started)"
            ),
            {"started": T0 - timedelta(minutes=5)},
        )
        await db.commit()

    await run_job(factory, "job", counted, {}, clock=clock)

    young, fresh = await runs(factory, "job")
    assert (young.status, young.finished_at) == ("running", None)
    assert fresh.status == "succeeded"


async def test_a_run_closed_as_abandoned_is_not_overwritten_when_it_finishes_late(
    factory: Factory,
) -> None:
    async def slow(ctx: JobContext) -> Mapping[str, int]:
        # while this run is "running", the next start (two hours later) closes it as abandoned
        await run_job(factory, "job", counted, {}, clock=lambda: T0 + timedelta(hours=2))
        return {"listed": 1}

    outcome = await run_job(factory, "job", slow, {}, clock=clock)

    assert outcome.status is JobStatus.SUCCEEDED  # the job itself did succeed
    first, second = await runs(factory, "job")
    assert (first.status, first.error_type) == (
        "failed",
        ABANDONED,
    )  # and the row keeps the closure
    assert second.status == "succeeded"


async def test_a_cancelled_run_is_recorded_and_the_cancellation_goes_on(factory: Factory) -> None:
    started = asyncio.Event()

    async def forever(ctx: JobContext) -> Mapping[str, int]:
        started.set()
        await asyncio.sleep(60)
        return {}

    task = asyncio.create_task(run_job(factory, "job", forever, {}, clock=clock))
    await asyncio.wait_for(started.wait(), timeout=30)  # the run is recorded and the job running
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task

    (run,) = await runs(factory, "job")
    assert (run.status, run.error_type, run.finished_at) == ("failed", CANCELLED, T0)


async def test_a_result_key_that_clashes_with_a_log_field_does_not_crash_a_finished_run(
    factory: Factory,
) -> None:
    async def clashing(ctx: JobContext) -> Mapping[str, int]:
        return {"job": 1, "outcome": 2, "event": 3}

    outcome = await run_job(factory, "job", clashing, {}, clock=clock)

    assert outcome.status is JobStatus.SUCCEEDED
    (run,) = await runs(factory, "job")
    assert (run.status, run.result) == ("succeeded", {"job": 1, "outcome": 2, "event": 3})


async def test_a_run_that_cannot_be_closed_raises_and_stays_running(factory: Factory) -> None:
    uses = 0

    def failing_on_the_second_use() -> AsyncSession:
        nonlocal uses
        uses += 1
        if uses == 2:  # the first is the start, the second the close
            raise ConnectionError("database went away")
        return factory()

    with pytest.raises(ConnectionError):
        await run_job(failing_on_the_second_use, "job", counted, {}, clock=clock)  # type: ignore[arg-type]

    (run,) = await runs(factory, "job")
    assert run.status == "running"


def _failing_on_the_second_use(factory: Factory) -> Callable[[], AsyncSession]:
    uses = 0

    def opener() -> AsyncSession:
        nonlocal uses
        uses += 1
        if uses == 2:  # the first is the start, the second the close
            raise ConnectionError("database went away")
        return factory()

    return opener


async def test_a_failed_job_whose_run_cannot_be_closed_still_reports_the_job_error(
    factory: Factory,
) -> None:
    opener = _failing_on_the_second_use(factory)

    outcome = await run_job(opener, "job", broken, {}, clock=clock)  # type: ignore[arg-type]

    assert (outcome.status, outcome.error_type) == (JobStatus.FAILED, "RuntimeError")
    (run,) = await runs(factory, "job")
    assert run.status == "running"  # the next start closes it as abandoned


async def test_a_cancelled_run_that_cannot_be_closed_is_still_a_cancellation(
    factory: Factory,
) -> None:
    started = asyncio.Event()

    async def forever(ctx: JobContext) -> Mapping[str, int]:
        started.set()
        await asyncio.sleep(60)
        return {}

    opener = _failing_on_the_second_use(factory)
    task = asyncio.create_task(run_job(opener, "job", forever, {}, clock=clock))  # type: ignore[arg-type]
    await asyncio.wait_for(started.wait(), timeout=30)
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
