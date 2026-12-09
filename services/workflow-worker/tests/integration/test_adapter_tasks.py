"""``WORKER_ADAPTERS=manual``: an adapter that makes a decision raises a human task instead.

The task is hard-coded in the adapter (``human_task``), goes to the queue ``simulated_systems`` and
belongs to no step or action of the workflow. Approving it with an answer raises the adapter's
normal response event. Committed rows, so these use the ``world`` of ``conftest``.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
import pytest_asyncio

from app.adapters.factory import default_adapters
from app.config import Settings
from app.db import get_session
from app.executor.factory import default_factory
from app.executor.outbox import scan_outbox
from app.executor.services import ExecutorServices
from app.main import create_app
from tests.integration.conftest import SYSTEM, World
from tests.integration.test_adapters import events
from tests.integration.test_executor import queue_row, row
from tests.integration.test_value_check import put_value, status_of

pytestmark = pytest.mark.usefixtures("clean", "adapter_queue_cleanup")


@pytest_asyncio.fixture(scope="module")
async def adapter_queue_cleanup(world: World) -> AsyncIterator[None]:
    """The queue of the adapter tasks is made on first use. Leave none of it behind: the seeds do
    not have it, and a later module counts the queues."""
    yield
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(
            "DELETE FROM runtime.task WHERE queue_uid IN "
            "(SELECT uid FROM config.queue WHERE queue_key = 'simulated_systems')"
        )
        await conn.exec_driver_sql("DELETE FROM config.queue WHERE queue_key = 'simulated_systems'")


ADDRESS = {"line1": "1 Main St", "city": "Austin", "state": "TX", "zip": "78701"}


def client_of(world: World) -> httpx.AsyncClient:
    app = create_app(Settings(database_url="postgresql://unused@localhost/none", allow_unauthenticated=True))

    async def session():  # type: ignore[no-untyped-def]
        async with world.sessions() as s:
            yield s

    app.dependency_overrides[get_session] = session
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
        headers={"X-Tenant-Scope": "00000000-0000-0000-0000-000000010000"},  # the super tenant
    )


async def run(world: World, mode: str = "manual") -> Any:
    return await scan_outbox(
        world.sessions, default_factory(), ExecutorServices(adapters=default_adapters(mode))
    )


async def call_row(
    world: World, case: uuid.UUID, operation: str, inputs: dict[str, Any]
) -> uuid.UUID:
    return await queue_row(
        world, case, action_type="call_adapter", payload={"operation": operation, "inputs": inputs}
    )


async def tasks_of(world: World, case: uuid.UUID) -> list[dict[str, Any]]:
    async with client_of(world) as c:
        response = await c.get("/tasks", params={"onboarding_id": str(case), "status": "open"})
    assert response.status_code == 200, response.text
    found: list[dict[str, Any]] = response.json()
    return found


async def answer(
    world: World, task: dict[str, Any], choice: str | None, **extra: Any
) -> httpx.Response:
    body: dict[str, Any] = {"actor": "tester", **extra}
    if choice is not None:
        body["answer"] = choice
    async with client_of(world) as c:
        return await c.post(f"/tasks/{task['task_id']}/approve", json=body)


async def tenant_numbers(world: World, case: uuid.UUID) -> list[tuple[str, str, str]]:
    async with world.engine.connect() as conn:
        found = await conn.exec_driver_sql(
            "SELECT t.id_type, t.id_value, t.status FROM runtime.tenant_id t "
            "JOIN runtime.onboarding_case c ON c.tenant_uid = t.tenant_uid "
            f"WHERE c.uid = '{case}' AND t.id_type <> 'salesforce_account' ORDER BY 1, 2"
        )
        return [(r[0], r[1], r[2]) for r in found]


async def result_of(world: World, case: uuid.UUID, field: str) -> Any:
    async with world.engine.connect() as conn:
        found = await conn.exec_driver_sql(
            "SELECT v.value_json FROM runtime.onboarding_case_value v "
            "JOIN config.data_field f ON f.uid = v.data_field_uid "
            f"WHERE v.onboarding_case_uid = '{case}' AND f.field_key = '{field}' AND v.is_current"
        )
        value = found.scalar_one_or_none()
    return value


# ------------------------------------------------------------------------------- the task
async def test_a_value_check_raises_a_task_in_place_of_the_simulated_answer(world: World) -> None:
    case = await world.case()
    await put_value(world, case, "dea_number", "AB1234563")
    uid = await call_row(world, case, "value_sources.check_value", {"field_key": "dea_number"})
    result = await run(world)
    assert result.sent == 1 and (await row(world, uid))["status"] == "done"
    assert await events(world, case) == [], "nobody answered: no event was raised"
    assert await status_of(world, case, "dea_number") == "pending"
    (task,) = await tasks_of(world, case)
    assert task["queue"] == "simulated_systems"
    assert task["title"].startswith("Value check")
    assert task["context"] == {"Field": "dea_number"}, "the value itself is not shown"
    assert task["completion_event_type"] == "value_sources.value.checked"
    assert [o["status"] for o in task["answer_options"]] == ["passed", "failed"]
    assert task["asks_values"] == [] and task["asks_identifiers"] == []


async def test_the_answer_passed_raises_the_response_event_and_marks_the_value(
    world: World,
) -> None:
    case = await world.case()
    await put_value(world, case, "license_state", "TX")
    await call_row(world, case, "value_sources.check_value", {"field_key": "license_state"})
    await run(world)
    (task,) = await tasks_of(world, case)
    done = await answer(world, task, "passed")
    assert done.status_code == 200, done.text
    assert done.json()["task"]["outcome"] == "passed"
    assert await events(world, case) == [("value_sources.value.checked", "passed")]
    assert await status_of(world, case, "license_state") == "passed"
    assert await tasks_of(world, case) == []


async def test_the_answer_failed_marks_the_value_a_discrepancy(world: World) -> None:
    case = await world.case()
    await put_value(world, case, "license_type", "MD")
    await call_row(world, case, "value_sources.check_value", {"field_key": "license_type"})
    await run(world)
    (task,) = await tasks_of(world, case)
    assert (await answer(world, task, "failed")).status_code == 200
    assert await events(world, case) == [("value_sources.value.checked", "failed")]
    assert await status_of(world, case, "license_type") == "discrepancy"


async def test_a_lookup_found_by_hibcc_needs_the_hin_the_person_types(world: World) -> None:
    case = await world.case()
    inputs = {"legal_name": "Patel Ophthalmology", "address": ADDRESS}
    await call_row(world, case, "hibcc.lookup", inputs)
    await run(world)
    (task,) = await tasks_of(world, case)
    assert task["title"].startswith("HIBCC lookup")
    assert task["context"]["Legal name"] == "Patel Ophthalmology"
    options = {o["status"]: o["ask_identifiers"] for o in task["answer_options"]}
    assert options == {"found": ["hin"], "not_found": []}
    without = await answer(world, task, "found")
    assert without.status_code == 422
    assert without.json()["error"]["code"] == "answer_needs_identifier"
    assert await events(world, case) == [], "a refused answer keeps nothing"
    done = await answer(world, task, "found", identifiers={"hin": "HIN-TYPED-1"})
    assert done.status_code == 200, done.text
    assert await events(world, case) == [("adapters.lookup.responded", "found")]
    assert (await result_of(world, case, "hibcc_result"))["found"] is True
    assert await tenant_numbers(world, case) == [("hin", "HIN-TYPED-1", "verified")]


async def test_a_lookup_not_found_is_still_a_result_the_step_can_use(world: World) -> None:
    case = await world.case()
    await call_row(world, case, "lexisnexis.lookup", {"legal_name": "X", "address": ADDRESS})
    await run(world)
    (task,) = await tasks_of(world, case)
    assert (await answer(world, task, "not_found")).status_code == 200
    assert await events(world, case) == [("adapters.lookup.responded", "not_found")]
    assert await result_of(world, case, "lexisnexis_result") == {"found": False}


async def test_the_npi_registry_knowing_the_number_verifies_it_without_typing(
    world: World,
) -> None:
    case = await world.case()
    await call_row(world, case, "npi.lookup", {"npi": "1234567893"})
    await run(world)
    (task,) = await tasks_of(world, case)
    assert [o["ask_identifiers"] for o in task["answer_options"]] == [[], []]
    assert (await answer(world, task, "found")).status_code == 200
    assert await tenant_numbers(world, case) == [("npi", "1234567893", "verified")]
    assert (await result_of(world, case, "npi_result"))["found"] is True


async def test_a_document_check_task_shows_the_document_and_offers_passed_or_failed(
    world: World,
) -> None:
    case = await world.case()
    inputs = {"document_type": "w9", "version": 2, "file_name": "w9.pdf"}
    await call_row(world, case, "document_ai.validate_document", inputs)
    await run(world)
    (task,) = await tasks_of(world, case)
    assert task["context"] == {"Document type": "w9", "File name": "w9.pdf", "Version": 2}
    assert task["completion_event_type"] == "document_ai.document.checked"
    assert [o["status"] for o in task["answer_options"]] == ["passed", "failed"]


# ------------------------------------------------------------------------------- the answer
async def test_an_answer_is_required_and_must_be_one_of_the_options(world: World) -> None:
    case = await world.case()
    await put_value(world, case, "dea_number", "AB1234563")
    await call_row(world, case, "value_sources.check_value", {"field_key": "dea_number"})
    await run(world)
    (task,) = await tasks_of(world, case)
    missing = await answer(world, task, None)
    assert (missing.status_code, missing.json()["error"]["code"]) == (422, "answer_required")
    unknown = await answer(world, task, "maybe")
    assert (unknown.status_code, unknown.json()["error"]["code"]) == (422, "unknown_answer")
    assert len(await tasks_of(world, case)) == 1, "still open: nothing was kept"
    assert await events(world, case) == []


async def test_an_answer_for_an_ordinary_task_is_refused(world: World) -> None:
    from app.repository.tasks import TaskRepository

    case = await world.case()
    async with world.sessions() as session:
        await TaskRepository(session).create(case, "sales_ops", "An ordinary task")
        await session.commit()
    (task,) = await tasks_of(world, case)
    assert task["answer_options"] == []
    refused = await answer(world, task, "passed")
    assert (refused.status_code, refused.json()["error"]["code"]) == (422, "answer_not_expected")


# ------------------------------------------------------------------------------- the modes
async def test_a_retried_send_raises_one_task_not_two(world: World) -> None:
    case = await world.case()
    await put_value(world, case, "dea_number", "AB1234563")
    uid = await call_row(world, case, "value_sources.check_value", {"field_key": "dea_number"})
    await run(world)
    async with world.engine.begin() as conn:  # the row is claimed again, as after a crash
        await conn.exec_driver_sql(
            "UPDATE runtime.outbox_action SET status = 'pending', next_attempt_at = now() "
            f"WHERE uid = '{uid}'"
        )
    await run(world)
    assert len(await tasks_of(world, case)) == 1


async def test_an_operation_that_decides_nothing_raises_no_task(world: World) -> None:
    case = await world.case()
    uid = await call_row(world, case, "salesforce.request_account_number", {})
    result = await run(world)
    assert result.sent == 1 and (await row(world, uid))["status"] == "done"
    assert await tasks_of(world, case) == [], "a request that is only accepted has no decision"


async def test_the_simulated_mode_still_answers_by_itself(world: World) -> None:
    case = await world.case()
    await put_value(world, case, "dea_number", "AB1234563")
    await call_row(world, case, "value_sources.check_value", {"field_key": "dea_number"})
    await run(world, "simulated")
    assert await tasks_of(world, case) == []
    assert await events(world, case) == [("value_sources.value.checked", "passed")]


async def test_no_step_or_action_of_a_workflow_sends_work_to_the_adapter_queue(
    world: World,
) -> None:
    async with world.engine.connect() as conn:
        used = (
            await conn.exec_driver_sql(
                "SELECT count(*) FROM config.workflow_step_action a JOIN config.queue q "
                "ON q.uid = a.queue_uid WHERE q.queue_key = 'simulated_systems'"
            )
        ).scalar_one()
    assert used == 0, "the adapter tasks are hard-coded in the adapters, not in a definition"


async def test_the_adapter_queue_is_not_part_of_the_seeds_and_is_made_on_first_use(
    world: World,
) -> None:
    async def queue_count() -> int:
        async with world.engine.connect() as conn:
            return int(
                (
                    await conn.exec_driver_sql(
                        "SELECT count(*) FROM config.queue WHERE queue_key = 'simulated_systems'"
                    )
                ).scalar_one()
            )

    case = await world.case()
    await put_value(world, case, "dea_number", "AB1234563")
    await call_row(world, case, "value_sources.check_value", {"field_key": "dea_number"})
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(
            "DELETE FROM runtime.task WHERE queue_uid IN "
            "(SELECT uid FROM config.queue WHERE queue_key = 'simulated_systems')"
        )
        await conn.exec_driver_sql("DELETE FROM config.queue WHERE queue_key = 'simulated_systems'")
    assert await queue_count() == 0
    await run(world)
    assert await queue_count() == 1
    (task,) = await tasks_of(world, case)
    assert task["queue"] == "simulated_systems"


# ------------------------------------------------------------------ the invitation (invite_user)
async def invite_row(world: World, case: uuid.UUID) -> uuid.UUID:
    uid = uuid.uuid4()
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(
            "INSERT INTO runtime.outbox_action (uid, created_by, updated_by, tenant_uid, "
            "onboarding_case_uid, action_type, payload, idempotency_key, status, retry_count, "
            "next_attempt_at) "
            f"VALUES ('{uid}', '{SYSTEM}', '{SYSTEM}', '{world.tenant}', '{case}', 'invite_user', "
            '\'{"what": "Invite the primary contact"}\'::jsonb, '
            f"'test:{uid}', 'pending', 0, now() - interval '1 second')"
        )
    return uid


async def test_in_manual_mode_the_invitation_raises_a_task_for_a_person(world: World) -> None:
    case = await world.case()
    uid = await invite_row(world, case)
    await run(world)
    assert (await row(world, uid))["status"] == "done", "handed over: a person does the rest"
    (task,) = await tasks_of(world, case)
    assert task["queue"] == "simulated_systems", "the yellow queue of the stand-in tasks"
    assert task["title"].startswith("Invitation: send the sign-in invitation")
    assert task["context"]["Opportunity"] and task["context"]["Customer"]
    assert task["answer_options"] == [], "nothing to choose: it is done or it is not"
    assert task["completion_event_type"] == "okta.invitation.sent", "S21 waits for this event"


async def test_a_person_completes_the_invitation_task_from_the_runner(world: World) -> None:
    case = await world.case()
    await invite_row(world, case)
    await run(world)
    (task,) = await tasks_of(world, case)
    response = await answer(world, task, None)
    assert response.status_code == 200, response.text
    assert await tasks_of(world, case) == [], "closed"
    assert ("okta.invitation.sent", None) in await events(world, case), "it flowed back"


async def test_when_the_adapters_are_not_manual_the_invitation_is_the_mock_and_makes_no_task(
    world: World,
) -> None:
    case = await world.case()
    uid = await invite_row(world, case)
    await run(world, "simulated")
    assert (await row(world, uid))["status"] == "done"
    assert await tasks_of(world, case) == []
    assert ("okta.invitation.sent", None) in await events(world, case), "the mock raises it"
