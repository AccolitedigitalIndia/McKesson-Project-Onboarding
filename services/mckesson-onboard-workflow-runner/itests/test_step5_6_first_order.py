"""Steps 5 and 6 of flow v2.4: lift the order block, then the GPO specialist closes the case.

Step 5 (the order block) starts at the gate of Step 4: Credit and MDM green and the approved pricing
loaded. MDM confirms the lift and the account is unlocked once. There is no test order, no master
data rejection, no first order and no hand-over any more (flow v2.4). Step 6 is one task: the GPO
specialist closes the case once the manufacturer declaration review is green; the close event
records the case status ``complete``. (Built for flow v2.1 as Steps 6 and 7; renumbered when Step 4
became the team review. The file keeps its old name because other itests import its helpers.)
"""

from __future__ import annotations

import httpx
from sqlalchemy.ext.asyncio import AsyncConnection

from itests.helpers import client, db, event, post, settle, step_status  # noqa: F401  (fixtures)
from itests.test_workflow_v2 import (  # noqa: F401  (fixtures)
    GPO_SIGN,
    answer,
    case_status,
    credit_reviewed,
    hibcc_has_a_hin,
    open_tasks,
    outbox_calls,
    titled,
    upload,
)

LIFT = "Check the account record is complete"
CLOSE = "Close the case"
DECLARATION_REVIEW = "Manufacturer declaration review"


async def send(client: httpx.AsyncClient, db: AsyncConnection, case: str, *args, **kw) -> None:  # type: ignore[no-untyped-def]  # noqa: ANN002, ANN003, F811
    assert (await post(client, event(*args, **kw))).status_code == 202
    await settle(db, case)


async def at_step_5(client: httpx.AsyncClient, db: AsyncConnection, opp: str) -> str:  # noqa: F811
    """A case at the order block: every function of Step 4 is done and the pricing is loaded."""
    case = await credit_reviewed(client, db, opp)
    for doc in ("credit_application", "personal_guarantee"):
        await upload(client, db, case, doc)
    await send(
        client,
        db,
        case,
        "salesforce.account.number_returned",
        {"onboarding_id": case},
        values={"sap_account_number": "SAP-1"},
    )
    assert (await answer(client, db, case, "GPO enrollment review", "reviewed")).status_code == 200
    await settle(db, case)
    assert GPO_SIGN in await open_tasks(db, case)
    for doc in ("gpo_enrollment_form", "declaration_merck", "declaration_pfizer"):
        await upload(client, db, case, doc)
    await send(client, db, case, "salesforce.pricing.approved", {"onboarding_id": case})
    assert (await answer(client, db, case, "MDM: review and create", "created")).status_code == 200
    await settle(db, case)
    assert (await step_status(db, case))["S05"] == "started"
    return case


async def finish_the_rest_of_step_4(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    case: str,
) -> None:
    """The manufacturer declaration review does not hold the order block, but the case is complete
    only when every step is done, and the GPO specialist closes it only after this review is green.
    Technology and Customer Success are sends (flow v2.4) with a read-only task each: those tasks
    do not gate the case."""
    assert (await answer(client, db, case, DECLARATION_REVIEW, "pass")).status_code == 200
    await settle(db, case)


async def unlock(client: httpx.AsyncClient, db: AsyncConnection, case: str) -> None:  # noqa: F811
    assert (await answer(client, db, case, LIFT, "confirm")).status_code == 200
    await settle(db, case)
    await send(client, db, case, "salesforce.account.unblocked", {"onboarding_id": case})


async def close_the_case(client: httpx.AsyncClient, db: AsyncConnection, case: str) -> None:  # noqa: F811
    """The GPO specialist's last task: it raises ``command_center.onboarding.closed``."""
    assert titled(await open_tasks(db, case), CLOSE)
    assert (await answer(client, db, case, CLOSE, "closed")).status_code == 200
    await settle(db, case)


async def test_confirming_the_lift_unlocks_the_account_once_and_asks_for_no_test_order(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await at_step_5(client, db, "v22-s5-1")
    assert titled(await open_tasks(db, case), LIFT)
    assert (await answer(client, db, case, LIFT, "confirm")).status_code == 200
    await settle(db, case)
    await settle(db, case)
    calls = await outbox_calls(db, case)
    assert calls.count("salesforce.unlock_account") == 1
    await send(client, db, case, "salesforce.account.unblocked", {"onboarding_id": case})
    tasks = await open_tasks(db, case)
    assert not titled(tasks, "Place and cancel"), "there is no test order any more (flow v2.4)"
    assert titled(tasks, "CUSTOMER_READY"), "the account is ready to order once it is unlocked"
    assert (await outbox_calls(db, case)).count("salesforce.unlock_account") == 1


async def test_step_5_is_done_when_the_account_is_unlocked_and_step_6_waits_for_the_declarations(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await at_step_5(client, db, "v22-s5-2")
    await unlock(client, db, case)
    status = await step_status(db, case)
    assert status["S05"] == "done" and status["S06"] == "started"
    assert not titled(await open_tasks(db, case), CLOSE), (
        "the close task waits for the manufacturer declaration review"
    )
    await finish_the_rest_of_step_4(client, db, case)
    assert titled(await open_tasks(db, case), CLOSE)
    assert await case_status(db, case) == "active"


async def test_the_gpo_specialist_closing_the_case_completes_it(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await at_step_5(client, db, "v22-s5-3")
    await unlock(client, db, case)
    await finish_the_rest_of_step_4(client, db, case)
    assert await case_status(db, case) == "active", "nobody closed the case yet"
    await close_the_case(client, db, case)
    assert (await step_status(db, case))["S06"] == "done"
    assert await case_status(db, case) == "complete"
    # nothing stays open on a closed case: the read-only notices nobody read are cancelled
    assert await open_tasks(db, case) == []
