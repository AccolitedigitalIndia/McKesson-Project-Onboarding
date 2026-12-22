"""The Temporal Schedules of the scheduled jobs: what is asked of the server, with no server.

The run itself (a Schedule fires, the job is recorded) is in itests/test_temporal_scheduled_jobs.py.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from structlog.testing import capture_logs
from temporalio.client import (
    ScheduleActionStartWorkflow,
    ScheduleAlreadyRunningError,
    ScheduleOverlapPolicy,
    ScheduleState,
    ScheduleUpdate,
)
from temporalio.exceptions import ApplicationError
from temporalio.service import RPCError, RPCStatusCode
from temporalio.testing import ActivityEnvironment

from app.config import Settings, get_settings
from app.temporal import job_activities
from app.temporal.job_activities import JobActivities
from app.temporal.models import JOB_BUDGET_SECONDS, JOB_TIMEOUT_SECONDS, RUN_JOB_ACTIVITY
from app.temporal.scheduled_jobs import (
    JobSchedule,
    build_schedule,
    ensure_job_schedules,
    job_schedules,
)

OFF = Settings(database_url="postgresql://x@localhost/db")  # the flag is not set
OFF_SAID = Settings(database_url="postgresql://x@localhost/db", scheduled_jobs_remove_when_off=True)
ON = Settings(database_url="postgresql://x@localhost/db", scheduled_jobs_enabled=True)
PAUSED = ScheduleState(paused=True, note="paused by a person")


def rpc(status: RPCStatusCode) -> RPCError:
    return RPCError("refused", status, b"")


class FakeHandle:
    def __init__(self, calls: list[str], *, delete_error: Exception | None = None) -> None:
        self.calls = calls
        self.updated: ScheduleUpdate | None = None
        self._delete_error = delete_error

    async def update(self, updater: Callable[[Any], ScheduleUpdate]) -> None:
        self.calls.append("update")
        current = SimpleNamespace(
            description=SimpleNamespace(schedule=SimpleNamespace(state=PAUSED))
        )
        self.updated = updater(current)

    async def delete(self) -> None:
        self.calls.append("delete")
        if self._delete_error is not None:
            raise self._delete_error


class FakeClient:
    def __init__(
        self,
        *,
        exists: bool = False,
        error: Exception | None = None,
        delete_error: Exception | None = None,
        hang: bool = False,
    ) -> None:
        self.calls: list[str] = []
        self.created: list[tuple[str, Any]] = []
        self.handle = FakeHandle(self.calls, delete_error=delete_error)
        self._exists = exists
        self._error = error
        self._hang = hang
        self.listed = 0
        self.existing_ids: list[str] = []
        self.list_error: Exception | None = None

    async def list_schedules(self) -> Any:
        self.listed += 1  # not in ``calls``: the tests of create and delete compare that list
        if self.list_error is not None:
            raise self.list_error
        ids = self.existing_ids

        async def items() -> Any:
            for schedule_id in ids:
                yield SimpleNamespace(id=schedule_id)

        return items()

    async def create_schedule(self, schedule_id: str, schedule: Any) -> None:
        self.calls.append("create")
        if self._hang:
            await asyncio.sleep(60)
        if self._error is not None:
            raise self._error
        if self._exists:
            raise ScheduleAlreadyRunningError()
        self.created.append((schedule_id, schedule))

    def get_schedule_handle(self, schedule_id: str) -> FakeHandle:
        self.calls.append(f"handle:{schedule_id}")
        return self.handle


def test_no_schedule_should_exist_unless_scheduled_jobs_are_switched_on() -> None:
    assert job_schedules(OFF) == []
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
    # a day missed in an outage is not replayed when the server comes back
    assert schedule.policy.catchup_window == timedelta(hours=1)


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
    assert client.handle.updated.schedule.state is PAUSED  # a person's pause stays
    assert client.handle.updated.schedule.spec.cron_expressions == ["0 2 * * *"]


async def test_a_schedule_is_deleted_when_jobs_are_switched_off_on_purpose() -> None:
    client = FakeClient()

    await ensure_job_schedules(client, OFF_SAID)  # type: ignore[arg-type]

    assert client.calls == ["handle:job-inactive-users", "delete"]
    assert client.created == []


async def test_nothing_is_sent_to_the_server_when_the_flag_is_not_set() -> None:
    client = FakeClient()

    await ensure_job_schedules(client, OFF)  # type: ignore[arg-type]

    assert client.calls == []  # QA, prod and a developer's runner touch no Schedule


async def test_nothing_to_delete_when_jobs_are_off_and_there_is_no_schedule() -> None:
    client = FakeClient(delete_error=rpc(RPCStatusCode.NOT_FOUND))

    await ensure_job_schedules(client, OFF_SAID)  # type: ignore[arg-type]  # must not raise

    assert client.calls == ["handle:job-inactive-users", "delete"]


async def test_a_server_error_is_logged_and_does_not_stop_the_worker() -> None:
    create = FakeClient(error=rpc(RPCStatusCode.PERMISSION_DENIED))
    delete = FakeClient(delete_error=rpc(RPCStatusCode.PERMISSION_DENIED))

    await ensure_job_schedules(create, ON)  # type: ignore[arg-type]  # must not raise
    await ensure_job_schedules(delete, OFF_SAID)  # type: ignore[arg-type]  # must not raise

    assert create.created == []


async def test_a_job_schedule_nobody_owns_is_reported_and_left_in_place() -> None:
    client = FakeClient()
    client.existing_ids = ["job-inactive-users", "job-retired", "other-thing"]

    with capture_logs() as logs:
        await ensure_job_schedules(client, ON)  # type: ignore[arg-type]

    orphaned = [entry["schedule_id"] for entry in logs if entry["event"] == "job_schedule_orphaned"]
    assert orphaned == ["job-retired"]  # only a ``job-`` one the code does not know
    assert "delete" not in client.calls


async def test_a_server_that_cannot_list_schedules_does_not_stop_the_rest() -> None:
    client = FakeClient()
    client.list_error = rpc(RPCStatusCode.UNIMPLEMENTED)

    await ensure_job_schedules(client, ON)  # type: ignore[arg-type]

    assert [schedule_id for schedule_id, _ in client.created] == ["job-inactive-users"]


async def test_nothing_is_listed_when_the_flag_is_not_set() -> None:
    client = FakeClient()

    await ensure_job_schedules(client, OFF)  # type: ignore[arg-type]

    assert client.listed == 0


async def test_a_server_that_does_not_answer_is_given_up_on() -> None:
    client = FakeClient(hang=True)

    await asyncio.wait_for(
        ensure_job_schedules(client, ON, timeout=0.05),  # type: ignore[arg-type]
        timeout=5,
    )

    assert client.calls == ["create"]  # tried, gave up, returned


async def test_a_cancel_is_not_swallowed() -> None:
    client = FakeClient(hang=True)
    task = asyncio.create_task(ensure_job_schedules(client, ON))  # type: ignore[arg-type]
    await asyncio.sleep(0.05)

    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task


async def test_an_unknown_job_fails_without_a_retry() -> None:
    activities = JobActivities(sessions=None, env={})  # type: ignore[arg-type]  # never reached

    with pytest.raises(ApplicationError) as raised:
        await ActivityEnvironment().run(activities.run_scheduled_job, "no_such_job")

    assert raised.value.type == "JobUnknown" and raised.value.non_retryable


async def test_a_job_that_outlives_its_budget_is_cancelled_and_fails_the_tick(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cancelled = False

    async def slow(*args: object, **kwargs: object) -> None:
        nonlocal cancelled
        try:
            await asyncio.sleep(60)
        except asyncio.CancelledError:
            cancelled = True  # run_job records the run as failed here
            raise

    monkeypatch.setattr(job_activities, "run_job", slow)
    activities = JobActivities(sessions=None, env={}, budget_seconds=0.05)  # type: ignore[arg-type]

    with pytest.raises(ApplicationError) as raised:
        await ActivityEnvironment().run(activities.run_scheduled_job, "inactive_users")

    assert cancelled
    assert raised.value.type == "JobTimeout" and raised.value.non_retryable


async def test_a_runner_with_jobs_off_refuses_a_tick_clearly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def never(*args: object, **kwargs: object) -> None:
        raise AssertionError("the job must not run")

    monkeypatch.setattr(job_activities, "run_job", never)
    activities = JobActivities(sessions=None, env={}, enabled=False)  # type: ignore[arg-type]

    with pytest.raises(ApplicationError) as raised:
        await ActivityEnvironment().run(activities.run_scheduled_job, "inactive_users")

    assert raised.value.type == "JobsOff" and raised.value.non_retryable


async def test_a_timeout_that_is_not_the_budget_is_not_called_a_job_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def connect_timed_out(*args: object, **kwargs: object) -> None:
        raise TimeoutError("could not connect to the database")

    monkeypatch.setattr(job_activities, "run_job", connect_timed_out)
    activities = JobActivities(sessions=None, env={}, budget_seconds=60)  # type: ignore[arg-type]

    with pytest.raises(TimeoutError):  # the real error, not an ApplicationError 'JobTimeout'
        await ActivityEnvironment().run(activities.run_scheduled_job, "inactive_users")


def test_the_job_budget_is_shorter_than_the_workflows_limit() -> None:
    # a Python activity without a heartbeat is not stopped by the workflow's limit
    assert JOB_BUDGET_SECONDS < JOB_TIMEOUT_SECONDS


def test_the_activity_is_registered_under_its_name() -> None:
    (activity_fn,) = JobActivities(sessions=None, env={}).all()  # type: ignore[arg-type]
    assert activity_fn.__temporal_activity_definition.name == RUN_JOB_ACTIVITY  # type: ignore[attr-defined]


@pytest.fixture
def runner_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://x@localhost/db")
    monkeypatch.setenv(
        "WORKFLOW_RUNNER_TOKENS",
        '{"bff-internal": "0123456789-0123456789-abcd", '
        '"event-source": "abcdefghij-abcdefghij-0123"}',
    )
    monkeypatch.delenv("SCHEDULED_JOBS_ENABLED", raising=False)
    monkeypatch.delenv("INACTIVE_USERS_CRON", raising=False)


@pytest.mark.usefixtures("runner_env")
def test_the_settings_are_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    off = get_settings()
    assert (off.scheduled_jobs_enabled, off.inactive_users_cron) == (False, "0 2 * * *")

    monkeypatch.setenv("SCHEDULED_JOBS_ENABLED", "true")
    monkeypatch.setenv("INACTIVE_USERS_CRON", "15 4 * * 1")
    on = get_settings()
    assert (on.scheduled_jobs_enabled, on.inactive_users_cron) == (True, "15 4 * * 1")


@pytest.mark.usefixtures("runner_env")
def test_only_a_flag_that_says_false_removes_the_schedule(monkeypatch: pytest.MonkeyPatch) -> None:
    assert get_settings().scheduled_jobs_remove_when_off is False  # not set: leave things alone

    monkeypatch.setenv("SCHEDULED_JOBS_ENABLED", "false")
    assert get_settings().scheduled_jobs_remove_when_off is True

    monkeypatch.setenv("SCHEDULED_JOBS_ENABLED", "true")
    assert get_settings().scheduled_jobs_remove_when_off is False


@pytest.mark.usefixtures("runner_env")
@pytest.mark.parametrize(
    ("value", "enabled", "removes"),
    [
        (" TRUE ", True, False),
        ("False", False, True),
        (" false ", False, True),
        ("0", False, False),  # not "false": nothing is removed (and a warning says why)
        ("no", False, False),
        ("yes", False, False),
        ("", False, False),
    ],
)
def test_the_flag_ignores_case_and_spaces_and_not_other_words(
    monkeypatch: pytest.MonkeyPatch, value: str, enabled: bool, removes: bool
) -> None:
    monkeypatch.setenv("SCHEDULED_JOBS_ENABLED", value)

    settings = get_settings()

    assert (settings.scheduled_jobs_enabled, settings.scheduled_jobs_remove_when_off) == (
        enabled,
        removes,
    )


@pytest.mark.usefixtures("runner_env")
def test_a_cron_that_is_not_five_fields_stops_the_start(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCHEDULED_JOBS_ENABLED", "true")
    monkeypatch.setenv("INACTIVE_USERS_CRON", "0 2 * *")

    with pytest.raises(RuntimeError, match="five fields"):
        get_settings()


@pytest.mark.usefixtures("runner_env")
def test_a_bad_cron_is_not_checked_while_jobs_are_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INACTIVE_USERS_CRON", "nonsense")

    assert get_settings().scheduled_jobs_enabled is False
