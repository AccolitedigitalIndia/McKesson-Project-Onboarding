"""A scheduled job on Temporal, end to end: the Schedule fires, the worker runs the job, the run is
recorded in ``onboard.job_run`` and the job's report rows are written.

Needs a throwaway database (``WORKFLOW_TEST_DATABASE_URL``) and a Temporal server that supports
Schedules (the time-skipping test server does not). By default the SDK downloads and starts the
local dev server (``TEMPORAL_CLI_PATH``: a ``temporal`` CLI already on the machine). Without
internet, start one yourself and give its address in ``TEMPORAL_TEST_ADDRESS``:

    docker run -d --name temporal-test -p 7233:7233 temporalio/temporal:latest \
        server start-dev --ip 0.0.0.0
    TEMPORAL_TEST_ADDRESS=localhost:7233
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from mckesson_db import normalize_url
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine
from temporalio.client import Client, WorkflowFailureError
from temporalio.service import RPCError, RPCStatusCode
from temporalio.testing import WorkflowEnvironment

from app.config import Settings
from app.temporal.job_activities import JobActivities
from app.temporal.scheduled_jobs import JobSchedule, ensure_job_schedules
from app.temporal.worker import build_worker

SCHEDULE_ID = JobSchedule("inactive_users", "0 2 * * *").schedule_id


@asynccontextmanager
async def temporal() -> AsyncIterator[Client]:
    """A client for a server that has Schedules; the Schedule of the test is removed afterwards."""
    address = os.environ.get("TEMPORAL_TEST_ADDRESS")
    if address:
        client = await Client.connect(address)
        try:
            yield client
        finally:
            # not found when the test failed before it was created: do not hide the real failure
            with contextlib.suppress(RPCError):
                await client.get_schedule_handle(SCHEDULE_ID).delete()
        return
    async with await WorkflowEnvironment.start_local(
        dev_server_existing_path=os.environ.get("TEMPORAL_CLI_PATH")
    ) as env:
        yield env.client


@pytest_asyncio.fixture
async def engine(database_url: str) -> AsyncIterator[AsyncEngine]:
    eng = create_async_engine(normalize_url(database_url))
    async with eng.begin() as conn:
        await conn.execute(text("DELETE FROM onboard.inactive_user_report_item"))
        await conn.execute(text("DELETE FROM onboard.job_run"))
        await conn.execute(text("DELETE FROM onboard.user WHERE email LIKE '%@jobs-itest.example'"))
    yield eng
    await eng.dispose()


async def _until(check: Callable[[], Awaitable[bool]], seconds: float = 60) -> None:
    deadline = asyncio.get_running_loop().time() + seconds
    while not await check():
        assert asyncio.get_running_loop().time() < deadline, "timed out"
        await asyncio.sleep(0.25)


def _settings() -> Settings:
    return Settings(
        database_url="postgresql://x@localhost/db",
        temporal_task_queue=f"jobs-{uuid.uuid4()}",
        scheduled_jobs_enabled=True,
    )


async def test_a_schedule_runs_the_job_and_the_run_is_recorded(engine: AsyncEngine) -> None:
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    stale = datetime.now(UTC) - timedelta(days=120)
    async with sessions() as db:
        await db.execute(
            text(
                'INSERT INTO onboard."user" '
                "(user_type, email, display_name, status, last_login_at) "
                "VALUES ('internal', 'idle@jobs-itest.example', 'Idle', 'active', :login)"
            ),
            {"login": stale},
        )
        await db.commit()

    settings = _settings()
    activities = JobActivities(sessions, env={"INACTIVE_USER_DAYS": "90"})
    async with temporal() as client:
        async with build_worker(client, settings, activities.all()):
            await ensure_job_schedules(client, settings)
            handle = client.get_schedule_handle(SCHEDULE_ID)
            await handle.trigger()

            async def recorded() -> bool:
                async with sessions() as db:
                    return bool(
                        await db.scalar(
                            text("SELECT count(*) FROM onboard.job_run WHERE status <> 'running'")
                        )
                    )

            await _until(recorded)

            # a restart finds the Schedule and leaves a person's pause alone
            await handle.pause(note="paused by a person")
            await ensure_job_schedules(client, settings)
            assert (await handle.describe()).schedule.state.paused

    async with sessions() as db:
        run = (
            await db.execute(
                text("SELECT job_name, status, result FROM onboard.job_run ORDER BY started_at")
            )
        ).one()
        listed = (
            await db.execute(
                text(
                    "SELECT i.days_inactive FROM onboard.inactive_user_report_item i "
                    'JOIN onboard."user" u ON u.uid = i.user_uid '
                    "WHERE u.email = 'idle@jobs-itest.example'"
                )
            )
        ).scalar_one()
    assert (run.job_name, run.status) == ("inactive_users", "succeeded")
    assert run.result["days"] == 90 and run.result["listed"] >= 1
    assert listed == 120


async def test_a_failing_job_fails_the_tick_and_is_recorded(engine: AsyncEngine) -> None:
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    settings = _settings()
    activities = JobActivities(sessions, env={})  # no INACTIVE_USER_DAYS: the job refuses to run
    async with temporal() as client:
        async with build_worker(client, settings, activities.all()):
            await ensure_job_schedules(client, settings)
            handle = client.get_schedule_handle(SCHEDULE_ID)
            await handle.trigger()

            async def recorded() -> bool:
                async with sessions() as db:
                    return bool(
                        await db.scalar(
                            text("SELECT count(*) FROM onboard.job_run WHERE status = 'failed'")
                        )
                    )

            await _until(recorded)

            # the tick itself ends failed in Temporal, with the activity's error type
            async def started() -> bool:
                return bool((await handle.describe()).info.recent_actions)

            await _until(started)
            action = (await handle.describe()).info.recent_actions[-1].action
            with pytest.raises(WorkflowFailureError) as failed:
                await client.get_workflow_handle(action.workflow_id).result()  # type: ignore[attr-defined]
            assert failed.value.cause.cause.type == "JobFailed"  # type: ignore[union-attr]

    async with sessions() as db:
        error_type = await db.scalar(text("SELECT error_type FROM onboard.job_run"))
    assert error_type == "JobConfigError"


async def test_switching_jobs_off_removes_the_schedule() -> None:
    on = _settings()
    off = Settings(
        database_url=on.database_url,
        temporal_task_queue=on.temporal_task_queue,
        scheduled_jobs_remove_when_off=True,  # SCHEDULED_JOBS_ENABLED=false, said on purpose
    )
    async with temporal() as client:
        await ensure_job_schedules(client, on)
        await client.get_schedule_handle(SCHEDULE_ID).describe()  # it exists

        await ensure_job_schedules(client, off)

        with pytest.raises(RPCError) as gone:
            await client.get_schedule_handle(SCHEDULE_ID).describe()
        assert gone.value.status == RPCStatusCode.NOT_FOUND
