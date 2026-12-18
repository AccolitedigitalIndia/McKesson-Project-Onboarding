"""Steps 6 and 7 of the V2.1 flow: lift the order block, the test order, the first order.

Step 6 starts at the gate of Step 5. MDM confirms the lift and the account is unlocked once; the
specialist places the test order (Master data may reject it, E18). Step 7 waits for the first
order, then the support period, then the hand-over.
"""

from __future__ import annotations

import httpx
from sqlalchemy.ext.asyncio import AsyncConnection

from itests.helpers import client, db, event, post, settle, step_status  # noqa: F401  (fixtures)
from itests.test_step5_team_review import (  # noqa: F401  (fixtures)
    CREDIT,
    GPO_ENROLLMENT,
    MDM,
    account_and_pricing,
    answer,
    at_step_5,
    hibcc_has_a_hin,
    open_tasks,
    send,
    titled,
)
from itests.test_workflow_v2 import case_status, outbox_calls

LIFT = "Check the account record is complete"
TEST_ORDER = "Place and cancel the $0.01 test order"
REJECTION = "Master data rejection"


async def at_step_6(client: httpx.AsyncClient, db: AsyncConnection, opp: str) -> str:  # noqa: F811
    case = await at_step_5(client, db, opp)
    await account_and_pricing(client, db, case)
    for title, status in ((CREDIT, "approved"), (GPO_ENROLLMENT, "pass"), (MDM, "pass")):
        assert (await answer(client, db, case, title, status)).status_code == 200
        await settle(db, case)
    assert (await step_status(db, case))["S06"] == "started"
    return case


async def unlock(client: httpx.AsyncClient, db: AsyncConnection, case: str) -> None:  # noqa: F811
    assert (await answer(client, db, case, LIFT, "confirm")).status_code == 200
    await settle(db, case)
    await send(client, db, case, "salesforce.account.unblocked", {"onboarding_id": case})


async def test_confirming_the_lift_unlocks_the_account_once_and_asks_for_the_test_order(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await at_step_6(client, db, "v21-s6-1")
    assert titled(await open_tasks(db, case), LIFT)
    assert (await answer(client, db, case, LIFT, "confirm")).status_code == 200
    await settle(db, case)
    await settle(db, case)
    calls = await outbox_calls(db, case)
    assert calls.count("salesforce.unlock_account") == 1
    await send(client, db, case, "salesforce.account.unblocked", {"onboarding_id": case})
    assert titled(await open_tasks(db, case), TEST_ORDER)
    assert (await outbox_calls(db, case)).count("salesforce.unlock_account") == 1


async def test_a_test_order_makes_the_customer_ready_and_step_7_waits_for_the_first_order(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await at_step_6(client, db, "v21-s6-2")
    await unlock(client, db, case)
    assert (await answer(client, db, case, TEST_ORDER, "done")).status_code == 200
    await settle(db, case)
    tasks = await open_tasks(db, case)
    assert titled(tasks, "CUSTOMER_READY")
    status = await step_status(db, case)
    assert status["S06"] == "done" and status["S07"] == "started"
    await send(client, db, case, "customer.first_order_placed", {"onboarding_id": case})
    await send(client, db, case, "workflow.timer.s07_support.due", {"onboarding_id": case})
    assert titled(await open_tasks(db, case), "Hand-over")
    assert (await answer(client, db, case, "Hand-over", "ack")).status_code == 200
    await settle(db, case)
    assert (await step_status(db, case))["S07"] == "done"
    assert await case_status(db, case) == "complete"


async def test_master_data_rejection_blocks_the_account_again_until_mdm_fixes_it(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await at_step_6(client, db, "v21-s6-3")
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
    case = await at_step_6(client, db, "v21-s6-4")
    await unlock(client, db, case)
    assert (await answer(client, db, case, TEST_ORDER, "done")).status_code == 200
    await settle(db, case)
    assert (
        await post(client, event("workflow.timer.s07_late_order.due", {"onboarding_id": case}))
    ).status_code == 202
    await settle(db, case)
    assert titled(await open_tasks(db, case), "No first order yet")
    assert await case_status(db, case) == "active"
