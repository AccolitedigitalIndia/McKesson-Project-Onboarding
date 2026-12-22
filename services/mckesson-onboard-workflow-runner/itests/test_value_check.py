"""Step S07: the check of a value, through the executor and the event door.

A pending value of a listed field gets a ``value_sources.check_value`` call; the answer comes back
as ``value_sources.value.checked`` and ``record_value_check`` sets the status of the current value.
Committed rows, so these use the ``world`` of ``conftest`` like ``test_adapters``.
"""

from __future__ import annotations

import uuid

import pytest

from app.adapters.factory import AdapterFactory, default_adapters
from app.adapters.values import CheckValue
from app.clients import ServiceClients
from app.executor.factory import default_factory
from app.executor.outbox import scan_outbox
from app.executor.services import ExecutorServices
from itests.conftest import SYSTEM, World
from itests.test_adapters import events
from itests.test_executor import queue_row, row

pytestmark = pytest.mark.usefixtures("clean")


class FailingClient:
    async def check(self, field_key: str) -> bool:
        return False


async def put_value(world: World, case: uuid.UUID, field: str, text: str) -> None:
    """A current, pending value of the onboarding, as the start event leaves it."""
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(
            "INSERT INTO runtime.onboarding_case_value (created_by, updated_by, tenant_uid, "
            "onboarding_case_uid, data_field_uid, version_no, value_text, source, source_system) "
            f"SELECT '{SYSTEM}', '{SYSTEM}', '{world.tenant}', '{case}', f.uid, 1, '{text}', "
            f"'customer', 'test' FROM config.data_field f WHERE f.field_key = '{field}'"
        )


async def status_of(world: World, case: uuid.UUID, field: str) -> str:
    async with world.engine.connect() as conn:
        found = await conn.exec_driver_sql(
            "SELECT v.validation_status FROM runtime.onboarding_case_value v "
            "JOIN config.data_field f ON f.uid = v.data_field_uid "
            f"WHERE v.onboarding_case_uid = '{case}' AND f.field_key = '{field}' AND v.is_current"
        )
        return str(found.scalar_one())


async def check_row(world: World, case: uuid.UUID, field: str) -> uuid.UUID:
    return await queue_row(
        world,
        case,
        action_type="call_adapter",
        payload={"operation": "value_sources.check_value", "inputs": {"field_key": field}},
    )


async def test_a_pending_value_passes_its_simulated_check_and_is_marked_passed(
    world: World,
) -> None:
    case = await world.case()
    await put_value(world, case, "dea_number", "AB1234563")
    assert await status_of(world, case, "dea_number") == "pending"
    uid = await check_row(world, case, "dea_number")
    result = await scan_outbox(
        world.sessions,
        default_factory(),
        ExecutorServices(adapters=default_adapters("simulated", ServiceClients.unconnected())),
    )
    assert result.sent == 1 and result.uids == [uid]
    assert (await row(world, uid))["status"] == "done"
    assert await events(world, case) == [("value_sources.value.checked", "passed")]
    assert await status_of(world, case, "dea_number") == "passed"


async def test_a_failed_check_marks_the_value_discrepancy(world: World) -> None:
    adapters = AdapterFactory()
    adapters.register(CheckValue, FailingClient())
    case = await world.case()
    await put_value(world, case, "license_state", "OH")
    await check_row(world, case, "license_state")
    await scan_outbox(world.sessions, default_factory(), ExecutorServices(adapters=adapters))
    assert await events(world, case) == [("value_sources.value.checked", "failed")]
    assert await status_of(world, case, "license_state") == "discrepancy"


async def test_only_the_checked_field_changes(world: World) -> None:
    case = await world.case()
    await put_value(world, case, "dea_number", "AB1234563")
    await put_value(world, case, "license_type", "MD")
    await check_row(world, case, "dea_number")
    await scan_outbox(
        world.sessions,
        default_factory(),
        ExecutorServices(adapters=default_adapters("simulated", ServiceClients.unconnected())),
    )
    assert await status_of(world, case, "dea_number") == "passed"
    assert await status_of(world, case, "license_type") == "pending"


async def test_a_check_for_a_field_the_onboarding_has_no_value_for_is_refused(
    world: World,
) -> None:
    case = await world.case()
    uid = await check_row(world, case, "dea_number")
    result = await scan_outbox(
        world.sessions,
        default_factory(),
        ExecutorServices(adapters=default_adapters("simulated", ServiceClients.unconnected())),
    )
    assert result.dead == 1
    assert (await row(world, uid))["last_error"] == "PermanentFailure"
