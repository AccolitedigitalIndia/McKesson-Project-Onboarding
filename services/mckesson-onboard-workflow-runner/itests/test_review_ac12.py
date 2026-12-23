"""MPL-1061, AC12: Sales always gets one review task. It shows the lookup results, the "Not
enriched" marker when a lookup did not answer, and the mandatory fields that are missing.

Workflow v2.1 draft (``itests/db/v2``), the controller, the executor and the simulated adapters in
one rolled-back transaction, as ``test_workflow_v2`` does.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncConnection

from itests.helpers import client, db, post, settle  # noqa: F401  (fixtures)
from itests.test_workflow_v2 import (
    MANDATORY,
    REVIEW_TITLE,
    SALES_REVIEW,
    answer,
    hibcc_has_a_hin,  # noqa: F401  (fixture)
    open_tasks,
    outbox_calls,
    rows,
    titled,
    v2_start,
)

NOT_ENRICHED_TITLE = (
    f"{SALES_REVIEW}, NOT ENRICHED (a lookup did not answer): "
    "release the case, run the lookups again, or cancel it"
)


async def begin(
    client: httpx.AsyncClient,  # noqa: F811
    opportunity: str,
    *,
    legal_name: str | None = None,
    without: tuple[str, ...] = (),
) -> str:
    body = v2_start(opportunity, without=without)
    if legal_name is not None:
        body["values"]["legal_name"] = legal_name
    response = await post(client, body)
    assert response.status_code == 202, response.text
    return str(response.json()["onboarding_case_uid"])


async def review_context(db: AsyncConnection, case: str) -> dict[str, Any]:  # noqa: F811
    """The context of the one open Sales review (the test fails if there is not exactly one)."""
    found = await rows(
        db,
        "SELECT title, context FROM runtime.task "
        f"WHERE onboarding_case_uid = '{case}' AND title LIKE '{SALES_REVIEW}%' "
        "AND status IN ('open', 'in_progress')",
    )
    assert len(found) == 1, found
    context = found[0][1]
    return json.loads(context) if isinstance(context, str) else dict(context)


@pytest.mark.usefixtures("hibcc_has_a_hin")
async def test_the_review_shows_what_each_lookup_found(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "ac12-results-1")
    await settle(db, case)
    assert list(await open_tasks(db, case)) == [REVIEW_TITLE], "one task, and not marked"
    context = await review_context(db, case)
    for line in ("LexisNexis result", "HIBCC result", "NPI registry result"):
        assert context[line]["found"] is True, (line, context)
    assert "Missing fields" not in context, "every mandatory field is there"
    assert "not_enriched" not in json.dumps(context)


async def test_a_lookup_that_does_not_answer_marks_the_review_not_enriched_and_the_case_goes_on(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    """A name containing ``[outage]`` makes LexisNexis and HIBCC (simulated) fail twice."""
    case = await begin(client, "ac12-marker-1", legal_name="Patel [outage]")
    await settle(db, case)
    tasks = await open_tasks(db, case)
    assert list(tasks) == [NOT_ENRICHED_TITLE], "one task, no team lead task, no dead end"
    assert tasks[NOT_ENRICHED_TITLE] == "bd.sales_ae"
    context = await review_context(db, case)
    assert context["LexisNexis result"] == {"not_enriched": True}
    assert context["HIBCC result"] == {"not_enriched": True}
    assert context["NPI registry result"]["found"] is True, "the NPI answered: shown as it is"
    assert "hibcc.request_hin" not in await outbox_calls(db, case), (
        "a HIBCC that did not answer is not a customer without a HIN"
    )


@pytest.mark.usefixtures("hibcc_has_a_hin")
async def test_the_review_names_the_mandatory_fields_that_sales_overrode(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "ac12-missing-1", without=("specialty",))
    await settle(db, case)
    assert not titled(await open_tasks(db, case), SALES_REVIEW), "held until Sales acts"
    done = await answer(client, db, case, MANDATORY, "override", note="the customer has none")
    assert done.status_code == 200, done.text
    await settle(db, case)
    assert (await review_context(db, case))["Missing fields"] == "specialty"
