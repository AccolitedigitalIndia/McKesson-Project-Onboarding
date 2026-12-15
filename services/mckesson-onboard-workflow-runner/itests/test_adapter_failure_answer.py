"""A real system that fails for good, through the executor (ADR-0010 D4, D10).

* an error that retrying cannot mend is dead at once, and the lookup answers ``error`` with its
  failure field set, so the workflow's rules can raise the task for the team lead;
* the catalog's ``default_timeout`` ends a call that runs too long, and its ``idempotent`` flag
  decides whether that call is tried again or given up;
* a mistake in our own configuration (inputs that do not fit) is not a failure of the system and
  answers nothing (``test_adapters.py`` covers it).

Committed rows, so these use the ``world`` of ``conftest`` like ``test_adapters``.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import pytest
import pytest_asyncio
from integration_core import PermanentError

from app.adapters.base import AdapterContext, AdapterResult
from app.adapters.factory import AdapterFactory
from app.adapters.failures import TIMEOUT_LABEL
from app.adapters.lookups import HibccRequestHin, NpiLookup
from app.executor.factory import default_factory
from app.executor.outbox import scan_outbox
from app.executor.services import ExecutorServices
from itests.conftest import World
from itests.test_adapters import events, lookup_payload, lookup_row, values
from itests.test_executor import queue_row, row

pytestmark = pytest.mark.usefixtures("clean")


class RefusedNpi(NpiLookup):
    """The registry refuses the request: nothing to try again."""

    async def call(self, ctx: AdapterContext) -> AdapterResult:
        raise PermanentError("refused", code="http_400")


class SlowNpi(NpiLookup):
    async def call(self, ctx: AdapterContext) -> AdapterResult:
        await asyncio.sleep(5)
        return AdapterResult("found", {"found": True})


class SlowHin(HibccRequestHin):
    async def call(self, ctx: AdapterContext) -> AdapterResult:
        await asyncio.sleep(5)
        return AdapterResult("found", {})


def services_with(operation: type[Any]) -> ExecutorServices:
    adapters = AdapterFactory()
    adapters.register(operation, None)
    return ExecutorServices(adapters=adapters)


async def set_timeout(world: World, adapter: str, operation: str, interval: str) -> None:
    async with world.engine.begin() as conn:
        await conn.exec_driver_sql(
            "UPDATE config.adapter_operation SET default_timeout = interval '" + interval + "' "
            "WHERE operation_key = '" + operation + "' AND adapter_uid = "
            "(SELECT uid FROM config.adapter WHERE adapter_key = '" + adapter + "')"
        )


@pytest_asyncio.fixture
async def short_timeouts(world: World) -> AsyncIterator[None]:
    await set_timeout(world, "npi", "lookup", "1 second")
    await set_timeout(world, "hibcc", "request_hin", "1 second")
    yield
    await set_timeout(world, "npi", "lookup", "30 seconds")
    await set_timeout(world, "hibcc", "request_hin", "60 seconds")


# ------------------------------------------------------------------------------ the answer
async def test_a_refusal_is_dead_at_once_and_the_lookup_answers_error(world: World) -> None:
    case = await world.case()
    uid = await lookup_row(world, case, "npi.lookup", "1467949560")
    result = await scan_outbox(world.sessions, default_factory(), services_with(RefusedNpi))
    assert result.dead == 1
    got = await row(world, uid)
    assert got["status"] == "dead_letter" and got["last_error"] == "PermanentError: http_400"
    assert sorted(await events(world, case), key=str) == [
        ("adapters.lookup.responded", "error"),
        ("executor.call.failed", None),
    ]
    recorded = await values(world, case)
    assert recorded["npi_failed"][0] is True and recorded["npi_failed"][1] == "lookup"
    assert "npi_result" not in recorded, "nothing was found, so nothing is recorded as found"


async def test_a_failure_that_the_workflow_does_not_model_answers_nothing(world: World) -> None:
    class RefusedHin(HibccRequestHin):
        async def call(self, ctx: AdapterContext) -> AdapterResult:
            raise PermanentError("refused", code="http_400")

    case = await world.case()
    await queue_row(
        world,
        case,
        action_type="call_adapter",
        payload=lookup_payload("hibcc.request_hin", "Acme"),
    )
    result = await scan_outbox(world.sessions, default_factory(), services_with(RefusedHin))
    assert result.dead == 1
    assert await events(world, case) == [("executor.call.failed", None)]
    assert await values(world, case) == {}


# ------------------------------------------------------------------------------ the catalog
@pytest.mark.usefixtures("short_timeouts")
async def test_a_call_past_its_timeout_is_tried_again_when_the_operation_is_idempotent(
    world: World,
) -> None:
    case = await world.case()
    uid = await lookup_row(world, case, "npi.lookup", "1467949560")
    result = await scan_outbox(world.sessions, default_factory(), services_with(SlowNpi))
    assert result.retried == 1
    got = await row(world, uid)
    assert got["status"] == "failed" and got["last_error"] == TIMEOUT_LABEL
    assert await events(world, case) == [] and await values(world, case) == {}


@pytest.mark.usefixtures("short_timeouts")
async def test_a_call_past_its_timeout_is_given_up_when_the_operation_is_not_idempotent(
    world: World,
) -> None:
    case = await world.case()
    uid = await queue_row(
        world,
        case,
        action_type="call_adapter",
        payload=lookup_payload("hibcc.request_hin", "Acme"),
    )
    result = await scan_outbox(world.sessions, default_factory(), services_with(SlowHin))
    assert result.dead == 1
    got = await row(world, uid)
    assert got["status"] == "dead_letter" and got["last_error"] == TIMEOUT_LABEL
