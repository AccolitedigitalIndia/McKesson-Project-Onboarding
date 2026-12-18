"""The Temporal Schedules of the scheduled jobs: what is asked of the server, with no server.

The run itself (a Schedule fires, the job is recorded) is in itests/test_temporal_scheduled_jobs.py.
"""

from __future__ import annotations

from collections.abc import Callable
from types import SimpleNamespace
from typing import Any

import pytest
from temporalio.client import (
    ScheduleActionStartWorkflow,
    ScheduleAlreadyRunningError,
    ScheduleOverlapPolicy,
    ScheduleUpdate,
)
from temporalio.exceptions import ApplicationError
from temporalio.testing import ActivityEnvironment

from app.config import Settings, get_settings
from app.temporal.job_activities import JobActivities
from app.temporal.models import RUN_JOB_ACTIVITY
from app.temporal.scheduled_jobs import (
    JobSchedule,
    build_schedule,
    ensure_job_schedules,
    job_schedules,
)

ON = Settings(database_url="postgresql://x@localhost/db", scheduled_jobs_enabled=True)


class FakeHandle:
    def __init__(self, calls: list[str]) -> None:
        self.calls = calls
        self.updated: ScheduleUpdate | None = None

    async def update(self, updater: Callable[[Any], ScheduleUpdate]) -> None:
        self.calls.append("update")
        current = SimpleNamespace(
            description=SimpleNamespace(schedule=SimpleNamespace(state="paused-in-the-ui"))
        )
        self.updated = updater(current)


class FakeClient:
    def __init__(self, *, exists: bool = False, error: Exception | None = None) -> None:
        self.calls: list[str] = []
        self.created: list[tuple[str, Any]] = []
        self.handle = FakeHandle(self.calls)
        self._exists = exists
        self._error = error

    async def create_schedule(self, schedule_id: str, schedule: Any) -> None:
        self.calls.append("create")
        if self._error is not None:
            raise self._error
        if self._exists:
            raise ScheduleAlreadyRunningError()
        self.created.append((schedule_id, schedule))

    def get_schedule_handle(self, schedule_id: str) -> FakeHandle:
        self.calls.append(f"handle:{schedule_id}")
        return self.handle


def test_no_schedule_is_kept_unless_scheduled_jobs_are_switched_on() -> None:
    assert job_schedules(Settings(database_url="postgresql://x@localhost/db")) == []
    assert job_schedules(ON) == [JobSchedule("inactive_users", "0 2 * * *")]


def test_the_schedule_starts_the_workflow_with_the_job_name_and_skips_overlaps() -> None:
    schedule = build_schedule(JobSchedule("inactive_users", "30 3 * * *"), ON)

    assert isinstance(schedule.action, ScheduleActionStartWorkflow)
    assert schedule.action.workflow == "ScheduledJobWorkflow"
    assert schedule.action.id == "job-inactive-users"
    assert schedule.action.task_queue == ON.temporal_task_queue
    assert schedule.spec.cron_expressions == ["30 3 * * *"]
    assert schedule.spec.time_zone_name == "UTC"
    assert schedule.policy.overlap is ScheduleOverlapPolicy.SKIP


async def test_a_new_schedule_is_created() -> None:
    client = FakeClient()

    await ensure_job_schedules(client, ON)  # type: ignore[arg-type]

    assert [schedule_id for schedule_id, _ in client.created] == ["job-inactive-users"]
    assert client.calls == ["create"]


async def test_a_schedule_that_exists_is_updated_and_keeps_its_state() -> None:
    client = FakeClient(exists=True)

    await ensure_job_schedules(client, ON)  # type: ignore[arg-type]

    assert client.calls == ["create", "handle:job-inactive-users", "update"]
    assert client.handle.updated is not None
    assert client.handle.updated.schedule.state == "paused-in-the-ui"  # a person's pause stays
    assert client.handle.updated.schedule.spec.cron_expressions == ["0 2 * * *"]


async def test_a_failure_is_logged_and_does_not_stop_the_worker() -> None:
    client = FakeClient(error=RuntimeError("permission denied"))

    await ensure_job_schedules(client, ON)  # type: ignore[arg-type]  # must not raise

    assert client.created == []


async def test_nothing_is_asked_of_the_server_when_jobs_are_off() -> None:
    client = FakeClient()

    await ensure_job_schedules(client, Settings(database_url="postgresql://x@localhost/db"))  # type: ignore[arg-type]

    assert client.calls == []


async def test_an_unknown_job_fails_without_a_retry() -> None:
    activities = JobActivities(sessions=None, env={})  # type: ignore[arg-type]  # never reached

    with pytest.raises(ApplicationError) as raised:
        await ActivityEnvironment().run(activities.run_scheduled_job, "no_such_job")

    assert raised.value.type == "JobUnknown" and raised.value.non_retryable


def test_the_activity_is_registered_under_its_name() -> None:
    (activity_fn,) = JobActivities(sessions=None, env={}).all()  # type: ignore[arg-type]
    assert activity_fn.__temporal_activity_definition.name == RUN_JOB_ACTIVITY  # type: ignore[attr-defined]


def test_the_settings_are_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://x@localhost/db")
    monkeypatch.setenv(
        "WORKFLOW_RUNNER_TOKENS",
        '{"bff-internal": "0123456789-0123456789-abcd", '
        '"event-source": "abcdefghij-abcdefghij-0123"}',
    )
    monkeypatch.delenv("SCHEDULED_JOBS_ENABLED", raising=False)
    monkeypatch.delenv("INACTIVE_USERS_CRON", raising=False)
    off = get_settings()
    assert (off.scheduled_jobs_enabled, off.inactive_users_cron) == (False, "0 2 * * *")

    monkeypatch.setenv("SCHEDULED_JOBS_ENABLED", "true")
    monkeypatch.setenv("INACTIVE_USERS_CRON", "15 4 * * 1")
    on = get_settings()
    assert (on.scheduled_jobs_enabled, on.inactive_users_cron) == (True, "15 4 * * 1")
