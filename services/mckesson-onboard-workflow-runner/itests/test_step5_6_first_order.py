"""Steps 5 and 6 of flow v2.3: lift the order block, the test order, the first order.

Step 5 (the order block) starts at the gate of Step 4: Credit and MDM green and the approved pricing
loaded. MDM confirms the lift and the account is unlocked once; the specialist places the test
order (Master data may reject it, E18). Step 6 waits for the first order, then the support period,
then the hand-over. (Built for flow v2.1 as Steps 6 and 7; renumbered when Step 4 became the
team review.)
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
TEST_ORDER = "Place and cancel the $0.01 test order"
REJECTION = "Master data rejection"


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
    """The manufacturer declarations, Technology and Customer Success do not hold the order block,
    but the case is complete only when every step is done. Technology and Customer Success are
    sends (flow v2.3): only the customer's request for Customer Center access is a task."""
    for title, status in (
        ("Manufacturer declaration review", "pass"),
        ("Request Customer Center access", "requested"),
    ):
        assert (await answer(client, db, case, title, status)).status_code == 200
        await settle(db, case)


async def unlock(client: httpx.AsyncClient, db: AsyncConnection, case: str) -> None:  # noqa: F811
    assert (await answer(client, db, case, LIFT, "confirm")).status_code == 200
    await settle(db, case)
    await send(client, db, case, "salesforce.account.unblocked", {"onboarding_id": case})


async def test_confirming_the_lift_unlocks_the_account_once_and_asks_for_the_test_order(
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
    assert titled(await open_tasks(db, case), TEST_ORDER)
    assert (await outbox_calls(db, case)).count("salesforce.unlock_account") == 1


async def test_a_test_order_makes_the_customer_ready_and_step_6_waits_for_the_first_order(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await at_step_5(client, db, "v22-s5-2")
    await unlock(client, db, case)
    assert (await answer(client, db, case, TEST_ORDER, "done")).status_code == 200
    await settle(db, case)
    tasks = await open_tasks(db, case)
    assert titled(tasks, "CUSTOMER_READY")
    status = await step_status(db, case)
    assert status["S05"] == "done" and status["S06"] == "started"
    await send(client, db, case, "customer.first_order_placed", {"onboarding_id": case})
    await send(client, db, case, "workflow.timer.s06_support.due", {"onboarding_id": case})
    assert titled(await open_tasks(db, case), "Hand-over")
    assert (await answer(client, db, case, "Hand-over", "ack")).status_code == 200
    await settle(db, case)
    assert (await step_status(db, case))["S06"] == "done"
    assert await case_status(db, case) == "active", (
        "Step 4 is not finished: the declarations review, Customer Center access"
    )
    await finish_the_rest_of_step_4(client, db, case)
    assert await case_status(db, case) == "complete"


async def test_master_data_rejection_blocks_the_account_again_until_mdm_fixes_it(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await at_step_5(client, db, "v22-s5-3")
    await unlock(client, db, case)
    assert (await answer(client, db, case, TEST_ORDER, "rejected")).status_code == 200
    await settle(db, case)
    tasks = await open_tasks(db, case)
    assert titled(tasks, REJECTION) and not titled(tasks, TEST_ORDER)
    assert (await answer(client, db, case, REJECTION, "fixed")).status_code == 200
    await settle(db, case)
    assert titled(await open_tasks(db, case), LIFT), "blocked again: the lift is asked again"
    await unlock(client, db, case)
    assert titled(await open_tasks(db, case), TEST_ORDER)
    assert (await outbox_calls(db, case)).count("salesforce.unlock_account") == 2


async def test_late_first_order_only_tells_the_lead(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await at_step_5(client, db, "v22-s5-4")
    await unlock(client, db, case)
    assert (await answer(client, db, case, TEST_ORDER, "done")).status_code == 200
    await settle(db, case)
    assert (
        await post(client, event("workflow.timer.s06_late_order.due", {"onboarding_id": case}))
    ).status_code == 202
    await settle(db, case)
    assert titled(await open_tasks(db, case), "No first order yet")
    assert await case_status(db, case) == "active"
