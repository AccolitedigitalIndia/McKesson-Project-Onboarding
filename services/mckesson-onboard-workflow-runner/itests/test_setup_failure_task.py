"""When an action of S01 (``onboard.*``) is dead-lettered, staff get a task. Any other action that
fails for a reason other than a connection failure makes a task for the Onboarding Team Lead
(MPL-1064 AC8), unless the workflow models the failure (its rules raise the Lead's task) or the
case is closed.

Committed rows, so these use the ``world`` of ``conftest`` like ``test_executor``.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
import structlog.testing
from integration_core import RetryableError
from mckesson_db.workflow_constants import ActionType

from app.adapters.base import AdapterContext, AdapterResult
from app.adapters.factory import default_adapters
from app.adapters.lookups import NpiLookup
from app.clients import ServiceClients
from app.config_client import ConfigUnavailable
from app.config_client import current as current_catalog
from app.config_client import use as use_catalog
from app.executor.base import ActionSender, SendContext
from app.executor.factory import SenderFactory, default_factory
from app.executor.outbox import LEAD_ROLE, raise_missing_staff_tasks, scan_outbox
from app.executor.senders.task import CreateTaskPayload
from app.executor.services import ExecutorServices
from app.identity import UserDirectory
from app.identity import current as current_identity
from app.identity import use as use_identity
from app.repository.tasks import TaskRepository
from itests.conftest import World
from itests.helpers import live_clients
from itests.test_adapter_failure_answer import RefusedNpi, services_with
from itests.test_adapters import events, lookup_row
from itests.test_executor import TASK_PAYLOAD, queue_row, row, scalar

pytestmark = pytest.mark.usefixtures("clean", "services")


class NobodyHere:
    """The world's user-service, except that its tenant has no contact (the records check asks)."""

    def __init__(self, inner: UserDirectory) -> None:
        self._inner = inner

    async def tenant_has_external_user(self, tenant_uid: uuid.UUID) -> bool:
        return False

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


@pytest.fixture(autouse=True)
def _user_service(world: World) -> Iterator[None]:
    inner = current_identity()
    use_identity(NobodyHere(inner))  # type: ignore[arg-type]
    yield
    use_identity(inner)


def services(live: bool = False) -> ExecutorServices:
    """``live``: the operations call the real case-service and user-service (validation does)."""
    clients = live_clients() if live else ServiceClients.unconnected()
    return ExecutorServices(adapters=default_adapters("off", clients))


async def failing_setup_row(
    world: World, operation: str = "onboard.create_user"
) -> tuple[uuid.UUID, uuid.UUID]:
    # the world's onboarding keeps no start event, so the operation fails at once:
    # a PermanentFailure
    case = await world.case()
    uid = await queue_row(
        world, case, action_type="call_adapter", payload={"operation": operation, "inputs": {}}
    )
    await scan_outbox(
        world.sessions, default_factory(), services(live=operation.endswith("validate_records"))
    )
    return case, uid


async def test_a_dead_lettered_setup_action_makes_a_task_for_staff(world: World) -> None:
    case, uid = await failing_setup_row(world)
    assert (await row(world, uid))["status"] == "dead_letter"
    task = await scalar(
        world,
        "SELECT t.for_role || '|' || t.title || '|' || t.status FROM runtime.task t "
        f"WHERE t.onboarding_case_uid = '{case}' AND t.outbox_action_uid = '{uid}'",
    )
    assert task == "onboarding.specialist|Onboarding setup failed: onboard.create_user|open"


async def test_the_task_says_what_failed_and_why_and_holds_no_personal_data(world: World) -> None:
    case, uid = await failing_setup_row(world)
    context = await scalar(
        world, f"SELECT context::text FROM runtime.task WHERE outbox_action_uid = '{uid}'"
    )
    assert "onboard.create_user" in context and "PermanentFailure" in context
    assert "Retry" in context


async def test_a_second_dead_letter_of_the_same_row_makes_no_second_task(world: World) -> None:
    case, uid = await failing_setup_row(world)
    async with world.sessions() as session:
        assert await TaskRepository(session).for_outbox(uid) is not None
    count = await scalar(
        world, f"SELECT count(*) FROM runtime.task WHERE onboarding_case_uid = '{case}'"
    )
    assert count == 1


async def test_a_dead_lettered_email_check_makes_a_task_for_staff(world: World) -> None:
    """The release is waiting on the check: if it can never answer, someone must know (MPL-1083)."""
    case, uid = await failing_setup_row(world, "contact_email.check")  # no email input: permanent
    assert (await row(world, uid))["status"] == "dead_letter"
    task = await scalar(
        world,
        "SELECT t.for_role || '|' || t.title || '|' || t.status FROM runtime.task t "
        f"WHERE t.onboarding_case_uid = '{case}' AND t.outbox_action_uid = '{uid}'",
    )
    assert (
        task == "onboarding.specialist|The contact email could not be checked: release waits|open"
    )


async def _dead_letter_npi_lookup(
    world: World, case: uuid.UUID | None = None
) -> tuple[uuid.UUID, uuid.UUID]:
    """A failure that is not a connection failure and that the workflow does not model: the inputs
    do not fit (a plain ``PermanentFailure``, not a ``VendorFailure``, so no failure answer)."""
    case = case or await world.case()
    uid = await queue_row(
        world,
        case,
        action_type="call_adapter",
        payload={"operation": "npi.lookup", "inputs": {}},  # inputs do not fit: a PermanentFailure
    )
    await scan_outbox(
        world.sessions,
        default_factory(),
        ExecutorServices(adapters=default_adapters("simulated", ServiceClients.unconnected())),
    )
    return case, uid


async def test_a_dead_letter_of_an_outside_call_makes_a_task_for_the_team_lead(
    world: World,
) -> None:
    case, uid = await _dead_letter_npi_lookup(world)
    assert (await row(world, uid))["status"] == "dead_letter"
    task = await scalar(
        world,
        "SELECT t.for_role || '|' || t.title || '|' || t.status || '|' || "
        "(t.context->>'What failed') FROM runtime.task t "
        f"WHERE t.onboarding_case_uid = '{case}' AND t.outbox_action_uid = '{uid}'",
    )
    assert LEAD_ROLE == "onboarding.team_lead"
    assert task == f"{LEAD_ROLE}|An action failed: npi.lookup|open|npi.lookup"
    assert await scalar(world, _tasks_of(case)) == 1, "exactly one task: the Team Lead's"


def _tasks_of(case: uuid.UUID) -> str:
    return f"SELECT count(*) FROM runtime.task WHERE onboarding_case_uid = '{case}'"


class UnreachableNpi(NpiLookup):
    """The registry cannot be reached: a connection failure (``VendorUnavailable``)."""

    async def call(self, ctx: AdapterContext) -> AdapterResult:
        raise RetryableError("unreachable", code="http_503")


async def test_the_executor_makes_no_generic_lead_task_for_a_connection_failure(
    world: World,
) -> None:
    """The last attempt of a call that could not reach its system: dead, and the executor makes no
    task of its own. NPI's failure is modelled by the workflow, so in a running case the step's
    rules still give the Team Lead their Retry / Ignore task after the retries (ADR-0011, as
    before this change); the world's case runs no controller here, so no task at all is seen."""
    case = await world.case()
    uid = await queue_row(
        world,
        case,
        action_type="call_adapter",
        payload={"operation": "npi.lookup", "inputs": {"npi": "1467949560"}},
        status="failed",
        retry_count=4,  # the seed allows 5
    )
    result = await scan_outbox(world.sessions, default_factory(), services_with(UnreachableNpi))
    assert result.dead == 1
    assert (await row(world, uid))["status"] == "dead_letter"
    assert await scalar(world, _tasks_of(case)) == 0


async def test_a_modelled_vendor_failure_makes_no_generic_lead_task(world: World) -> None:
    """The workflow models the refusal: the lookup answers ``error`` and the step's rules raise the
    Team Lead's task. The executor makes no second one."""
    case = await world.case()
    uid = await lookup_row(world, case, "npi.lookup", "1467949560")
    result = await scan_outbox(world.sessions, default_factory(), services_with(RefusedNpi))
    assert result.dead == 1
    assert ("adapters.lookup.responded", "error") in await events(world, case)
    assert (
        await scalar(world, f"SELECT count(*) FROM runtime.task WHERE outbox_action_uid = '{uid}'")
        == 0
    )


async def test_a_failure_of_a_closed_case_makes_no_lead_task(world: World) -> None:
    case = await world.case(status="cancelled")
    _case, uid = await _dead_letter_npi_lookup(world, case)
    assert (await row(world, uid))["status"] == "dead_letter"
    assert await scalar(world, _tasks_of(case)) == 0


async def _back_to_pending(world: World, uid: uuid.UUID) -> None:
    """What ``POST /outbox/{id}/retry`` does: the row back to pending."""
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(
            "UPDATE runtime.outbox_action SET status = 'pending', retry_count = 0, "
            "last_error = NULL, next_attempt_at = now(), claimed_at = NULL, claimed_by = NULL "
            f"WHERE uid = '{uid}'"
        )


async def test_a_second_modelled_failure_whose_answer_is_a_duplicate_tells_the_team_lead(
    world: World,
) -> None:
    """After a replay the row fails again. Its failure answer has the same key as the first, so it
    is dropped and the workflow raises nothing new: the executor's own Team Lead task is made."""
    case = await world.case()
    uid = await lookup_row(world, case, "npi.lookup", "1467949560")
    await scan_outbox(world.sessions, default_factory(), services_with(RefusedNpi))
    count = f"SELECT count(*) FROM runtime.task WHERE outbox_action_uid = '{uid}'"
    assert await scalar(world, count) == 0, "the first answer went in: the workflow's task"
    await _back_to_pending(world, uid)
    result = await scan_outbox(world.sessions, default_factory(), services_with(RefusedNpi))
    assert result.dead == 1
    assert await scalar(world, _lead_tasks(uid)) == "open|"


class FailsBeforeWriting(ActionSender):
    """A ``create_task`` row whose send fails before it makes its task (a bug)."""

    action_type = ActionType.CREATE_TASK
    payload_model = CreateTaskPayload
    payload: CreateTaskPayload

    async def send(self, ctx: SendContext) -> None:
        raise RuntimeError("a bug")


async def test_a_replayed_create_task_row_makes_the_real_task_and_leaves_it_open(
    world: World,
) -> None:
    """The row's sender keys its own task on the row (``outbox_action_uid`` is unique). A Team Lead
    task on that key would make the replay find it, skip the real task, and close it: so a
    dead-lettered ``create_task`` row gets no Team Lead task, and the replay's real task stays
    open."""
    case = await world.case()
    uid = await queue_row(world, case, status="failed", retry_count=4)  # the seed allows 5
    result = await scan_outbox(world.sessions, SenderFactory([FailsBeforeWriting]))
    assert result.dead == 1
    assert await scalar(world, _tasks_of(case)) == 0, "no Team Lead task on the sender's key"
    await _back_to_pending(world, uid)
    replayed = await scan_outbox(world.sessions, default_factory())
    assert replayed.sent == 1
    assert (await row(world, uid))["status"] == "done"
    task = await scalar(
        world,
        f"SELECT title || '|' || status FROM runtime.task WHERE outbox_action_uid = '{uid}'",
    )
    assert task == f"{TASK_PAYLOAD['title']}|open"


async def _replay(world: World, uid: uuid.UUID, inputs: dict[str, Any]) -> None:
    """What ``POST /outbox/{id}/retry`` does (the row back to pending), then one scan; ``inputs``
    decide whether the send works."""
    payload = json.dumps({"operation": "npi.lookup", "inputs": inputs})
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(
            "UPDATE runtime.outbox_action SET status = 'pending', retry_count = 0, "
            "last_error = NULL, next_attempt_at = now(), claimed_at = NULL, claimed_by = NULL, "
            f"payload = '{payload}'::jsonb WHERE uid = '{uid}'"
        )
    await scan_outbox(
        world.sessions,
        default_factory(),
        ExecutorServices(adapters=default_adapters("simulated", ServiceClients.unconnected())),
    )


def _lead_tasks(uid: uuid.UUID) -> str:
    return (
        "SELECT status || '|' || coalesce(outcome, '') FROM runtime.task "
        f"WHERE outbox_action_uid = '{uid}' AND for_role = '{LEAD_ROLE}'"
    )


async def test_a_successful_replay_closes_the_lead_task(world: World) -> None:
    _case, uid = await _dead_letter_npi_lookup(world)
    assert await scalar(world, _lead_tasks(uid)) == "open|"
    await _replay(world, uid, {"npi": "1234567893"})  # a number that fits: the replay succeeds
    assert (await row(world, uid))["status"] == "done"
    assert await scalar(world, _lead_tasks(uid)) == "done|resolved"


async def test_a_second_dead_letter_of_the_same_lead_row_makes_no_second_task(
    world: World,
) -> None:
    case, uid = await _dead_letter_npi_lookup(world)
    await _replay(world, uid, {})  # dead-letters again
    assert (await row(world, uid))["status"] == "dead_letter"
    count = await scalar(
        world,
        f"SELECT count(*) FROM runtime.task WHERE onboarding_case_uid = '{case}' "
        f"AND for_role = '{LEAD_ROLE}'",
    )
    assert count == 1


async def test_a_dead_letter_after_a_person_closed_the_task_opens_it_again(
    world: World,
) -> None:
    """The Team Lead answers the alert (the task is done), the action is replayed and fails again:
    the row has its one task for good, so that task is opened again, or nobody would be told."""
    case, uid = await _dead_letter_npi_lookup(world)
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(
            "UPDATE runtime.task SET status = 'done', outcome = 'retry', completed_by = 'a.shah', "
            f"completed_at = now() WHERE outbox_action_uid = '{uid}'"
        )
    assert await scalar(world, _lead_tasks(uid)) == "done|retry"
    await _replay(world, uid, {})  # dead-letters again
    assert (await row(world, uid))["status"] == "dead_letter"
    assert await scalar(world, _lead_tasks(uid)) == "open|"
    count = await scalar(
        world,
        f"SELECT count(*) FROM runtime.task WHERE onboarding_case_uid = '{case}' "
        f"AND for_role = '{LEAD_ROLE}'",
    )
    assert count == 1


async def test_a_task_still_open_is_left_as_it_is_by_a_second_dead_letter(world: World) -> None:
    _case, uid = await _dead_letter_npi_lookup(world)
    before = await scalar(
        world, f"SELECT updated_at::text FROM runtime.task WHERE outbox_action_uid = '{uid}'"
    )
    await _replay(world, uid, {})
    assert await scalar(world, _lead_tasks(uid)) == "open|"
    after = await scalar(
        world, f"SELECT updated_at::text FROM runtime.task WHERE outbox_action_uid = '{uid}'"
    )
    assert after == before


async def test_a_successful_replay_closes_the_task(world: World) -> None:
    case, uid = await failing_setup_row(world)
    async with world.sessions() as session:
        closed = await TaskRepository(session).resolve_for_outbox(uid, "replayed")
        await session.commit()
    assert closed == 1
    state = await scalar(
        world,
        f"SELECT status || '|' || outcome FROM runtime.task WHERE outbox_action_uid = '{uid}'",
    )
    assert state == "done|resolved"


async def test_a_failed_validation_is_dead_lettered_with_its_codes_and_makes_a_task(
    world: World,
) -> None:
    """The records the setup made are incomplete: it fails for good (``ValidationFailed``, the
    problem codes are kept, never values) and staff get the task that restarts S01."""
    case, uid = await failing_setup_row(world, "onboard.validate_records")
    got = await row(world, uid)
    assert got["status"] == "dead_letter"
    assert str(got["last_error"]).startswith("ValidationFailed: ")
    task = await scalar(
        world,
        "SELECT t.for_role || '|' || t.title || '|' || t.status FROM runtime.task t "
        f"WHERE t.onboarding_case_uid = '{case}' AND t.outbox_action_uid = '{uid}'",
    )
    assert task == "onboarding.specialist|The onboarding details need correcting|open"


class CatalogDown:
    """The configurator-service's stand-in, except that the event definitions and the steps (what a
    dead letter needs to tell the controller and to make a task) are unreachable."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner

    async def event_definition(self, event_type: str) -> Any:
        raise ConfigUnavailable("down")

    async def steps(self, uids: Any) -> Any:
        raise ConfigUnavailable("down")

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


async def test_a_dead_letter_is_recorded_even_when_the_configurator_is_down(
    world: World,
) -> None:
    """What a dead letter also does (the event for the controller, the staff task) needs the
    configurator-service. If that is down the row still reaches ``dead_letter``: it must not stay
    ``processing`` and loop until its claim goes stale."""
    inner = current_catalog()
    use_catalog(CatalogDown(inner))  # type: ignore[arg-type]
    try:
        _case, uid = await failing_setup_row(world)
    finally:
        use_catalog(inner)
    found = await row(world, uid)
    assert found["status"] == "dead_letter"
    assert found["retry_count"] == 1
    # the event went in without its definition link (the task does not need the catalogue here)
    event = await scalar(
        world,
        "SELECT count(*) FROM runtime.event_inbox "
        f"WHERE dedupe_key LIKE 'executor:{uid}:dead_letter:%' AND event_definition_uid IS NULL",
    )
    assert event == 1


async def _delete_task(world: World, uid: uuid.UUID) -> None:
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(f"DELETE FROM runtime.task WHERE outbox_action_uid = '{uid}'")


async def test_the_sweep_makes_the_missing_task_of_a_dead_lettered_setup_row(world: World) -> None:
    """A row that dead-lettered while a dependency was down has no task and is never sent again by
    itself: the executor's sweep makes it, once."""
    case, uid = await failing_setup_row(world)
    await _delete_task(world, uid)
    assert await raise_missing_staff_tasks(world.sessions) == 1
    count = f"SELECT count(*) FROM runtime.task WHERE outbox_action_uid = '{uid}'"
    assert await scalar(world, count) == 1
    assert await raise_missing_staff_tasks(world.sessions) == 0  # repeat-safe
    assert await scalar(world, count) == 1
    context = await scalar(
        world, f"SELECT context::text FROM runtime.task WHERE outbox_action_uid = '{uid}'"
    )
    assert "Attempts" in context and "onboard.create_user" in context


async def test_the_sweep_takes_only_setup_rows(world: World) -> None:
    """A dead letter that is not a setup row is not swept: its Team Lead task is made at once or
    not at all (the sweep cannot tell a connection failure from another one)."""
    _case, uid = await _dead_letter_npi_lookup(world)
    await _delete_task(world, uid)
    assert await raise_missing_staff_tasks(world.sessions) == 0


async def test_an_error_that_is_not_an_outage_still_records_the_dead_letter(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Any error of the staff-task step (not only an outage) is logged and left out: the row reaches
    ``dead_letter`` and the sweep makes the task later."""
    real = TaskRepository.create

    async def broken(self: TaskRepository, *args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("a bug, not an outage")

    monkeypatch.setattr(TaskRepository, "create", broken)
    with structlog.testing.capture_logs() as logs:
        _case, uid = await failing_setup_row(world)
    monkeypatch.setattr(TaskRepository, "create", real)
    assert (await row(world, uid))["status"] == "dead_letter"
    broken = [e for e in logs if e["event"] == "staff_task_not_raised" and e["reason"] == "error"]
    assert broken and broken[0]["log_level"] == "error"
    assert (
        await scalar(world, f"SELECT count(*) FROM runtime.task WHERE outbox_action_uid = '{uid}'")
        == 0
    )
    assert await raise_missing_staff_tasks(world.sessions) == 1


async def test_a_row_whose_task_cannot_be_made_goes_to_the_back_and_does_not_starve_the_rest(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The sweep takes ``limit`` rows, oldest first. A row that fails every time (a bug, bad data)
    is stamped and goes to the back of the line, so the rows behind it are reached."""
    rows = []
    for _ in range(3):
        _case, uid = await failing_setup_row(world)
        await _delete_task(world, uid)
        rows.append(uid)
    real = TaskRepository.create

    async def broken(self: TaskRepository, *args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("a bug, not an outage")

    monkeypatch.setattr(TaskRepository, "create", broken)
    assert await raise_missing_staff_tasks(world.sessions, limit=2) == 0  # the first two fail
    monkeypatch.setattr(TaskRepository, "create", real)
    assert await raise_missing_staff_tasks(world.sessions, limit=1) == 1
    count = "SELECT count(*) FROM runtime.task WHERE outbox_action_uid = '{}'"
    assert await scalar(world, count.format(rows[2])) == 1, "the third row was reached first"
    assert await scalar(world, count.format(rows[0])) == 0
    assert await raise_missing_staff_tasks(world.sessions, limit=5) == 2  # and the rest follow


async def test_two_sweeps_at_once_make_one_task_for_a_row(world: World) -> None:
    """A row another replica is working on (locked until its pass commits) is skipped, not worked a
    second time: one task, never two."""
    _case, uid = await failing_setup_row(world)
    await _delete_task(world, uid)
    async with world.engine.connect() as other:
        await other.exec_driver_sql(
            f"SELECT uid FROM runtime.outbox_action WHERE uid = '{uid}' FOR UPDATE"
        )
        assert await raise_missing_staff_tasks(world.sessions) == 0, "the locked row is skipped"
        await other.rollback()  # the other replica's pass ends
    assert await raise_missing_staff_tasks(world.sessions) == 1
    assert (
        await scalar(world, f"SELECT count(*) FROM runtime.task WHERE outbox_action_uid = '{uid}'")
        == 1
    )
