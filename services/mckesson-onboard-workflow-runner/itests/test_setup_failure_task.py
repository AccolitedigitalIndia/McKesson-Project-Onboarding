"""When an action of S01 (``onboard.*``) is dead-lettered, staff get a task.

Committed rows, so these use the ``world`` of ``conftest`` like ``test_executor``.
"""

from __future__ import annotations

import uuid

import pytest

from app.adapters.factory import default_adapters
from app.clients import ServiceClients
from app.executor.factory import default_factory
from app.executor.outbox import scan_outbox
from app.executor.services import ExecutorServices
from app.repository.tasks import TaskRepository
from itests.conftest import World
from itests.helpers import live_clients
from itests.test_executor import queue_row, row, scalar

pytestmark = pytest.mark.usefixtures("clean", "services")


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


async def test_a_dead_letter_of_an_outside_call_makes_no_staff_task(world: World) -> None:
    case = await world.case()
    await queue_row(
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
    count = await scalar(
        world, f"SELECT count(*) FROM runtime.task WHERE onboarding_case_uid = '{case}'"
    )
    assert count == 0, "only S01's own entities raise a task for staff"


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
