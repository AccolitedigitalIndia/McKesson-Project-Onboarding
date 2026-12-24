"""AC12: a lookup is cut off at its timeout, asked once more, and then ends as "not enriched".

Committed rows through the executor, like ``test_adapters``. The timeout is shortened for the test
(``AdapterFactory.lookup_timeout_seconds``; it is 60 s in a deployment, the flow's rule).
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any

import pytest

from app.adapters.base import AdapterError
from app.adapters.factory import AdapterFactory
from app.adapters.lookups import LexisNexisLookup
from app.executor.factory import default_factory
from app.executor.outbox import scan_outbox
from app.executor.services import ExecutorServices
from itests.conftest import World
from itests.test_adapters import events, lookup_row, values
from itests.test_executor import row

pytestmark = pytest.mark.usefixtures("clean")


class Script:
    """A lookup client that does what it is told on each call: ``"silent"`` never answers,
    ``"outage"`` cannot answer, a dict answers. After the script it repeats the last step."""

    def __init__(self, *steps: str | dict[str, Any]) -> None:
        self.steps = list(steps)
        self.calls = 0

    async def lookup(
        self, system: str, query: Mapping[str, Any], *, tenant_code: str
    ) -> dict[str, Any] | None:
        step = self.steps[min(self.calls, len(self.steps) - 1)]
        self.calls += 1
        if step == "silent":
            await asyncio.sleep(3600)
        if step == "outage":
            raise AdapterError("the system cannot answer")
        assert isinstance(step, dict)
        return step


def services_with(client: Script, *, timeout: float = 0.2) -> ExecutorServices:
    adapters = AdapterFactory()
    adapters.lookup_timeout_seconds = timeout
    adapters.register(LexisNexisLookup, client)
    return ExecutorServices(adapters=adapters)


async def test_a_lookup_that_never_answers_is_asked_twice_then_marked_not_enriched(
    world: World,
) -> None:
    client = Script("silent")
    case = await world.case()
    uid = await lookup_row(world, case, "lexisnexis.lookup")
    result = await scan_outbox(world.sessions, default_factory(), services_with(client))
    assert result.sent == 1 and result.retried == 0 and result.dead == 0
    assert client.calls == 2, "the call and one retry"
    assert (await row(world, uid))["status"] == "done"
    assert await events(world, case) == [("adapters.lookup.responded", "ignored")]
    answer, source, _ = (await values(world, case))["lexisnexis_result"]
    assert answer == {"not_enriched": True} and source == "lookup"


async def test_a_system_that_is_down_twice_is_marked_not_enriched_not_retried_for_hours(
    world: World,
) -> None:
    client = Script("outage")
    case = await world.case()
    uid = await lookup_row(world, case, "lexisnexis.lookup")
    result = await scan_outbox(world.sessions, default_factory(), services_with(client))
    assert result.sent == 1 and client.calls == 2
    assert (await row(world, uid))["status"] == "done"
    answer, _, _ = (await values(world, case))["lexisnexis_result"]
    assert answer == {"not_enriched": True}


async def test_a_lookup_that_answers_on_the_retry_is_an_ordinary_answer(world: World) -> None:
    client = Script("silent", {"reference": "abc"})
    case = await world.case()
    await lookup_row(world, case, "lexisnexis.lookup")
    await scan_outbox(world.sessions, default_factory(), services_with(client))
    assert client.calls == 2
    assert await events(world, case) == [("adapters.lookup.responded", "found")]
    answer, _, _ = (await values(world, case))["lexisnexis_result"]
    assert answer == {"found": True, "reference": "abc", "data": {"reference": "abc"}}


async def test_a_lookup_that_answers_at_once_is_called_once(world: World) -> None:
    client = Script({"reference": "abc"})
    case = await world.case()
    await lookup_row(world, case, "lexisnexis.lookup")
    await scan_outbox(world.sessions, default_factory(), services_with(client))
    assert client.calls == 1


async def test_a_mismatch_is_recorded_with_the_answer(world: World) -> None:
    client = Script({"legal_name": "Other Clinic LLC"})
    case = await world.case()
    await lookup_row(world, case, "lexisnexis.lookup", "Patel")
    await scan_outbox(world.sessions, default_factory(), services_with(client))
    answer, _, _ = (await values(world, case))["lexisnexis_result"]
    assert answer["mismatch"] == ["legal_name"]
