"""``call_adapter`` rows through the executor: the call, the answer as an event, the failures.

Committed rows, so these use the ``world`` of ``conftest`` like ``test_executor``.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_asyncio
from mckesson_db.workflow_constants import ActionType

from app.adapters.base import AdapterContext, AdapterOperation, AdapterResult
from app.adapters.factory import AdapterFactory, default_adapters
from app.adapters.lookups import NameAndAddress
from app.clients import ServiceClients
from app.executor.factory import default_factory
from app.executor.outbox import scan_outbox
from app.executor.services import ExecutorServices
from itests.conftest import SYSTEM, World
from itests.test_executor import queue_row, row, scalar

pytestmark = pytest.mark.usefixtures("clean")

# HIBCC (simulated) has a HIN for a tenant whose code ends in an odd digit. The world's tenant is
# WORLD_TEST, which does not, so each test of this module runs with an odd one, and sets another
# where it needs to. The code is put back, because the world removes the tenant by it.
ODD, EVEN = "WORLD_TEST_1", "WORLD_TEST_2"


async def set_tenant_code(world: World, code: str) -> None:
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(
            f"UPDATE onboard.tenant SET tenant_code = '{code}' WHERE uid = '{world.tenant}'"
        )


@pytest_asyncio.fixture(autouse=True)
async def odd_tenant(world: World) -> AsyncIterator[None]:
    await set_tenant_code(world, ODD)
    yield
    await set_tenant_code(world, "WORLD_TEST")


async def identifiers(world: World) -> list[tuple[str, str, str]]:
    async with world.engine.connect() as conn:
        found = await conn.exec_driver_sql(
            "SELECT id_type AS kind, id_value AS value, source FROM runtime.tenant_id "
            f"WHERE tenant_uid = '{world.tenant}' ORDER BY id_value"
        )
        return [(r["kind"], r["value"], r["source"]) for r in found.mappings()]


ADDRESS = {"city": "Austin", "state": "TX"}


def simulated() -> ExecutorServices:
    return ExecutorServices(adapters=default_adapters("simulated", ServiceClients.unconnected()))


def lookup_payload(operation: str, name: str = "Patel Ophthalmology") -> dict[str, Any]:
    if operation == "npi.lookup":
        return {"operation": operation, "inputs": {"npi": name}}
    return {"operation": operation, "inputs": {"legal_name": name, "address": ADDRESS}}


async def lookup_row(
    world: World, case: uuid.UUID, operation: str, name: str = "Patel"
) -> uuid.UUID:
    return await queue_row(
        world, case, action_type="call_adapter", payload=lookup_payload(operation, name)
    )


async def events(world: World, case: uuid.UUID) -> list[tuple[str, str | None]]:
    async with world.engine.connect() as conn:
        found = await conn.exec_driver_sql(
            "SELECT event_type AS kind, payload->>'status' AS status FROM runtime.event_inbox "
            f"WHERE onboarding_case_uid = '{case}' ORDER BY received_at, uid"
        )
        return [(r["kind"], r["status"]) for r in found.mappings()]


async def values(world: World, case: uuid.UUID) -> dict[str, tuple[Any, str, int]]:
    async with world.engine.connect() as conn:
        found = await conn.exec_driver_sql(
            # a flag is stored in value_boolean, a structure in value_json: read whichever is set
            "SELECT f.field_key AS field, "
            "COALESCE(v.value_json, to_jsonb(v.value_boolean)) AS answer, v.source AS source, "
            "v.version_no AS version FROM runtime.onboarding_case_value v "
            "JOIN config.data_field f ON f.uid = v.data_field_uid "
            f"WHERE v.onboarding_case_uid = '{case}' AND v.is_current"
        )
        return {r["field"]: (r["answer"], r["source"], r["version"]) for r in found.mappings()}


# ------------------------------------------------------------------------------ the answer
async def test_a_hibcc_lookup_is_called_and_its_answer_is_recorded_through_the_event_door(
    world: World,
) -> None:
    case = await world.case()
    uid = await lookup_row(world, case, "hibcc.lookup")
    result = await scan_outbox(world.sessions, default_factory(), simulated())
    assert result.sent == 1 and result.uids == [uid]
    got = await row(world, uid)
    assert got["status"] == "done" and got["sent"]
    assert await events(world, case) == [("adapters.lookup.responded", "found")]
    recorded = await values(world, case)
    answer, source, version = recorded["hibcc_result"]
    assert (
        answer["found"] is True and answer["simulated"] is True and answer["hin"].startswith("SIM")
    )
    assert source == "lookup" and version == 1
    assert set(recorded) == {"hibcc_result"}, "only its own field"


async def test_the_answer_event_is_stored_for_the_controller_like_any_event(world: World) -> None:
    case = await world.case()
    await lookup_row(world, case, "hibcc.lookup")
    await scan_outbox(world.sessions, default_factory(), simulated())
    stored = await scalar(
        world,
        "SELECT status || '|' || source || '|' || dedupe_key FROM runtime.event_inbox "
        f"WHERE onboarding_case_uid = '{case}'",
    )
    row_uid = await scalar(
        world, f"SELECT uid FROM runtime.outbox_action WHERE onboarding_case_uid = '{case}'"
    )
    assert stored == f"new|adapters|adapter:{row_uid}:response"


async def test_hibcc_says_not_found_for_a_tenant_whose_code_ends_in_an_even_digit(
    world: World,
) -> None:
    await set_tenant_code(world, EVEN)
    case = await world.case()
    await lookup_row(world, case, "hibcc.lookup")
    await scan_outbox(world.sessions, default_factory(), simulated())
    assert await events(world, case) == [("adapters.lookup.responded", "not_found")]
    assert (await values(world, case))["hibcc_result"][0] == {"found": False}
    assert await identifiers(world) == [], "no HIN to record"


async def test_a_found_hin_is_recorded_for_the_tenant_as_an_identifier(world: World) -> None:
    case = await world.case()
    await lookup_row(world, case, "hibcc.lookup")
    await scan_outbox(world.sessions, default_factory(), simulated())
    found = await identifiers(world)
    assert len(found) == 1
    kind, value, source = found[0]
    assert (kind, source) == ("hin", "adapters") and value.startswith("SIM")
    status = await scalar(
        world, f"SELECT status FROM runtime.tenant_id WHERE tenant_uid = '{world.tenant}'"
    )
    assert status == "verified", "HIBCC itself said so"
    answer = (await values(world, case))["hibcc_result"][0]
    assert answer["hin"] == value, "the same HIN is in the answer and in the identifiers"
    recorded_for = await scalar(
        world,
        f"SELECT onboarding_case_uid FROM runtime.tenant_id WHERE tenant_uid = '{world.tenant}'",
    )
    assert recorded_for == case, "the onboarding that learned it"


async def test_a_hin_that_is_found_again_is_not_recorded_twice(world: World) -> None:
    first, second = await world.case(), await world.case()
    for case in (first, second):
        await lookup_row(world, case, "hibcc.lookup")
    await scan_outbox(world.sessions, default_factory(), simulated())
    assert len(await identifiers(world)) == 1, "the same customer, the same HIN"


async def test_requesting_a_hin_is_sent_and_raises_no_event_because_hibcc_answers_later(
    world: World,
) -> None:
    await set_tenant_code(world, EVEN)
    case = await world.case()
    uid = await queue_row(
        world,
        case,
        action_type="call_adapter",
        payload=lookup_payload("hibcc.request_hin"),
    )
    result = await scan_outbox(world.sessions, default_factory(), simulated())
    assert result.sent == 1
    assert (await row(world, uid))["status"] == "done"
    assert await events(world, case) == [] and await values(world, case) == {}
    assert await identifiers(world) == [], "the HIN is issued later"


async def test_a_hin_request_to_a_system_that_cannot_answer_is_retried(world: World) -> None:
    case = await world.case()
    uid = await queue_row(
        world,
        case,
        action_type="call_adapter",
        payload=lookup_payload("hibcc.request_hin", "Acme [outage]"),
    )
    assert (await scan_outbox(world.sessions, default_factory(), simulated())).retried == 1
    assert (await row(world, uid))["status"] == "failed"


async def test_the_three_lookups_each_record_their_own_field(world: World) -> None:
    case = await world.case()
    for operation in ("lexisnexis.lookup", "hibcc.lookup", "npi.lookup"):
        await lookup_row(world, case, operation, "1234567893" if operation == "npi.lookup" else "P")
    result = await scan_outbox(world.sessions, default_factory(), simulated())
    assert result.sent == 3
    assert set(await values(world, case)) == {"lexisnexis_result", "hibcc_result", "npi_result"}
    kinds = sorted(i[0] for i in await identifiers(world))
    assert kinds == ["hin", "npi"], "HIBCC gives a HIN, the registry confirms the NPI"
    assert len(await events(world, case)) == 3


# ------------------------------------------------------------------------------ failures
async def test_a_system_that_cannot_answer_is_tried_twice_then_marked_not_enriched(
    world: World,
) -> None:
    """Flow v2.1: no dead end. The case goes on to the Sales review, marked not enriched (the
    timeouts and the marker are in ``test_lookup_not_enriched``)."""
    case = await world.case()
    uid = await lookup_row(world, case, "hibcc.lookup", "Acme [outage]")
    result = await scan_outbox(world.sessions, default_factory(), simulated())
    assert result.sent == 1 and result.retried == 0
    assert (await row(world, uid))["status"] == "done"
    assert await events(world, case) == [("adapters.lookup.responded", "ignored")]
    answer, _, _ = (await values(world, case))["hibcc_result"]
    assert answer == {"not_enriched": True}


async def test_inputs_that_do_not_fit_are_dead_at_once_and_the_controller_is_told(
    world: World,
) -> None:
    case = await world.case()
    uid = await queue_row(
        world,
        case,
        action_type="call_adapter",
        payload={"operation": "hibcc.lookup", "inputs": {"legal_name": "x"}},  # no address
    )
    result = await scan_outbox(world.sessions, default_factory(), simulated())
    assert result.dead == 1
    assert (await row(world, uid))["status"] == "dead_letter"
    assert await events(world, case) == [("executor.call.failed", None)]


async def test_an_answer_the_event_refuses_is_dead_at_once(world: World) -> None:
    """The operation names a field the event may not write: a configuration mistake."""

    class WrongField(AdapterOperation):
        key = "hibcc.lookup"
        inputs_model = NameAndAddress
        response_event = "adapters.lookup.responded"
        result_field = "legal_name"  # E11 may write only the three lookup results

        async def call(self, ctx: AdapterContext) -> AdapterResult:
            return AdapterResult("found", {"found": True})

    adapters = AdapterFactory()
    adapters.register(WrongField, None)
    case = await world.case()
    uid = await lookup_row(world, case, "hibcc.lookup")
    result = await scan_outbox(
        world.sessions, default_factory(), ExecutorServices(adapters=adapters)
    )
    assert result.dead == 1
    assert (await row(world, uid))["last_error"] == "PermanentFailure"
    assert await values(world, case) == {}, "nothing of the refused answer is kept"


# ------------------------------------------------------------------------------ what waits
async def test_an_operation_with_no_adapter_is_left_pending_and_untouched(world: World) -> None:
    case = await world.case()
    invite = await queue_row(
        world,
        case,
        action_type="call_adapter",
        payload={"operation": "okta.create_user_and_invite", "inputs": {}},
    )
    result = await scan_outbox(world.sessions, default_factory(), simulated())
    assert result.uids == []
    got = await row(world, invite)
    assert got["status"] == "pending" and got["retry_count"] == 0 and not got["claimed"]


async def test_with_the_adapters_off_every_lookup_waits(world: World) -> None:
    case = await world.case()
    uid = await lookup_row(world, case, "hibcc.lookup")
    assert (await scan_outbox(world.sessions, default_factory())).uids == []
    assert (await row(world, uid))["status"] == "pending"


async def test_a_task_is_still_sent_when_a_lookup_waits(world: World) -> None:
    case = await world.case()
    waiting = await queue_row(
        world, case, action_type="call_adapter", payload={"operation": "okta.x", "inputs": {}}
    )
    task = await queue_row(world, case)
    result = await scan_outbox(world.sessions, default_factory(), simulated())
    assert result.uids == [task]
    assert (await row(world, waiting))["status"] == "pending"


# ------------------------------------------------------------------------------ a repeat
async def test_a_send_that_is_repeated_makes_the_answer_count_once(world: World) -> None:
    case = await world.case()
    uid = await lookup_row(world, case, "hibcc.lookup")
    await scan_outbox(world.sessions, default_factory(), simulated())
    async with (
        world.engine.begin() as conn
    ):  # as if the executor had died before it was marked done
        await conn.exec_driver_sql(
            "UPDATE runtime.outbox_action SET status = 'failed', sent_at = NULL, "
            f"next_attempt_at = now() - interval '1 second' WHERE uid = '{uid}'"
        )
    again = await scan_outbox(world.sessions, default_factory(), simulated())
    assert again.sent == 1
    assert await events(world, case) == [("adapters.lookup.responded", "found")], "one event"
    assert (await values(world, case))["hibcc_result"][2] == 1, "one version"
    assert len(await identifiers(world)) == 1, "one identifier"
    assert (await row(world, uid))["status"] == "done"


def test_the_adapter_action_type_is_what_the_sender_sends() -> None:
    from app.executor.senders.adapter import CallAdapterSender

    assert CallAdapterSender.action_type is ActionType.CALL_ADAPTER
    assert ActionType.CALL_ADAPTER in default_factory().types


async def record_unverified_npi(world: World, case: uuid.UUID, value: str) -> None:
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(
            "INSERT INTO runtime.tenant_id (created_by, updated_by, tenant_uid, "
            "onboarding_case_uid, id_type, id_value, source) "
            f"VALUES ('{SYSTEM}', '{SYSTEM}', '{world.tenant}', "
            f"'{case}', 'npi', '{value}', 'salesforce')"
        )


async def test_an_npi_the_registry_knows_becomes_verified(world: World) -> None:
    case = await world.case()
    await record_unverified_npi(world, case, "1234567893")
    await lookup_row(world, case, "npi.lookup", "1234567893")
    await scan_outbox(world.sessions, default_factory(), simulated())
    assert await identifiers(world) == [("npi", "1234567893", "salesforce")]
    status = await scalar(
        world,
        "SELECT status FROM runtime.tenant_id "
        f"WHERE tenant_uid = '{world.tenant}' AND id_type = 'npi'",
    )
    assert status == "verified"


async def test_an_npi_the_registry_does_not_know_stays_unverified(world: World) -> None:
    case = await world.case()
    await record_unverified_npi(world, case, "0000000000")  # the simulation: not in the registry
    await lookup_row(world, case, "npi.lookup", "0000000000")
    await scan_outbox(world.sessions, default_factory(), simulated())
    assert (await values(world, case))["npi_result"][0] == {"found": False}
    status = await scalar(
        world,
        "SELECT status FROM runtime.tenant_id "
        f"WHERE tenant_uid = '{world.tenant}' AND id_type = 'npi'",
    )
    assert status == "unverified"
