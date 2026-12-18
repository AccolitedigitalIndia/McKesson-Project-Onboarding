"""Step 5 of the V2.1 flow: the team review (Credit, MDM, GPO, Technology, Customer Success).

Each function is a task for its team on its own start condition. A failure gives the team lead
a task, a problem the case owner. The gate to Step 6 is Credit and MDM green and the approved
pricing loaded.
"""

from __future__ import annotations

import httpx
from sqlalchemy.ext.asyncio import AsyncConnection

from itests.helpers import client, db, event, post, settle, step_status  # noqa: F401  (fixtures)
from itests.test_evaluation import rows
from itests.test_workflow_v2 import (  # noqa: F401  (fixtures)
    CLOSE_INTAKE,
    INTAKE,
    INTAKE_ANSWERS,
    all_documents_valid,
    answer,
    case_status,
    hibcc_has_a_hin,
    open_tasks,
    signed_in,
    titled,
)

CREDIT = "Credit review"
MDM = "Review and create the SAP account"
GPO_ENROLLMENT = "GPO enrollment"
DECLARATION = "Manufacturer Declaration"
TECHNOLOGY = "Technology setup"


async def at_step_5(client: httpx.AsyncClient, db: AsyncConnection, opp: str) -> str:  # noqa: F811
    case = await signed_in(client, db, opp)
    assert (
        await answer(client, db, case, INTAKE, "submitted", values=INTAKE_ANSWERS)
    ).status_code == 200
    await settle(db, case)
    await all_documents_valid(client, db, case)
    assert (await answer(client, db, case, CLOSE_INTAKE, "closed")).status_code == 200
    await settle(db, case)
    assert (await step_status(db, case))["S05"] == "started"
    return case


async def send(client: httpx.AsyncClient, db: AsyncConnection, case: str, *args, **kw) -> None:  # noqa: F811
    assert (await post(client, event(*args, **kw))).status_code == 202
    await settle(db, case)


async def account_and_pricing(client: httpx.AsyncClient, db: AsyncConnection, case: str) -> None:  # noqa: F811
    await send(
        client,
        db,
        case,
        "salesforce.account.number_returned",
        {"onboarding_id": case},
        values={"sap_account_number": "SAP-1"},
    )
    await send(client, db, case, "salesforce.pricing.approved", {"onboarding_id": case})


async def test_the_functions_that_can_start_have_a_task_for_their_own_team(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await at_step_5(client, db, "v21-s5-1")
    tasks = await open_tasks(db, case)
    assert tasks[titled(tasks, CREDIT)[0]] == "credit.specialist"
    assert tasks[titled(tasks, DECLARATION)[0]] == "gpo.specialist"
    assert tasks[titled(tasks, TECHNOLOGY)[0]] == "technology.specialist"
    assert not titled(tasks, MDM), "MDM waits for Credit, pricing and GPO enrollment"
    assert not titled(tasks, GPO_ENROLLMENT), "GPO enrollment waits for the account number"


async def test_mdm_is_called_last_and_the_gate_opens_with_credit_mdm_and_pricing(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await at_step_5(client, db, "v21-s5-2")
    await account_and_pricing(client, db, case)
    assert (await answer(client, db, case, CREDIT, "approved")).status_code == 200
    await settle(db, case)
    tasks = await open_tasks(db, case)
    assert titled(tasks, GPO_ENROLLMENT) and not titled(tasks, MDM)
    assert titled(tasks, "Credit approved"), "the customer is told"
    assert (await answer(client, db, case, GPO_ENROLLMENT, "pass")).status_code == 200
    await settle(db, case)
    assert titled(await open_tasks(db, case), MDM)
    assert (await step_status(db, case))["S05"] == "started"
    assert (await answer(client, db, case, MDM, "pass")).status_code == 200
    await settle(db, case)
    # Technology and the declaration are still open: they do not block the gate
    assert titled(await open_tasks(db, case), TECHNOLOGY)
    assert (await step_status(db, case))["S05"] == "done"


async def test_a_failure_is_the_leads_decision_and_a_restart_asks_the_team_again(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await at_step_5(client, db, "v21-s5-3")
    assert (await answer(client, db, case, TECHNOLOGY, "fail")).status_code == 200
    await settle(db, case)
    lead = "Technology failed"
    assert (await open_tasks(db, case))[titled(await open_tasks(db, case), lead)[0]] == (
        "onboarding.team_lead"
    )
    no_note = await answer(client, db, case, lead, "restart")
    assert no_note.status_code == 422, "a restart needs a reason"
    restarted = await answer(client, db, case, lead, "restart", note="Retry after the VPN fix")
    assert restarted.status_code == 200, restarted.text
    await settle(db, case)
    tasks = await open_tasks(db, case)
    assert titled(tasks, TECHNOLOGY) and not titled(tasks, lead)
    assert await case_status(db, case) == "active"


async def test_return_to_onboarding_gives_the_case_owner_a_task_and_resolving_sends_it_back(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await at_step_5(client, db, "v21-s5-4")
    assert (await answer(client, db, case, CREDIT, "needs_info")).status_code == 200
    await settle(db, case)
    problem = "Credit found a problem"
    assert (await open_tasks(db, case))[titled(await open_tasks(db, case), problem)[0]] == (
        "onboarding.specialist"
    )
    assert (await answer(client, db, case, problem, "resolved")).status_code == 200
    await settle(db, case)
    assert titled(await open_tasks(db, case), CREDIT), "back to Credit"


async def test_a_declined_credit_lets_sales_terminate_and_has_no_override_by_default(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await at_step_5(client, db, "v21-s5-5")
    assert (await answer(client, db, case, CREDIT, "declined")).status_code == 200
    await settle(db, case)
    declined = "Credit declined"
    assert (await open_tasks(db, case))[titled(await open_tasks(db, case), declined)[0]] == (
        "bd.sales_ae"
    )
    options = await rows(
        db,
        "SELECT jsonb_agg(a->>'status') FROM runtime.task t, jsonb_array_elements(t.answers) a "
        f"WHERE t.onboarding_case_uid = '{case}' AND t.title LIKE '{declined}%' "
        "AND t.status IN ('open', 'in_progress')",
    )
    assert options[0][0] == ["terminate"], "the override is off for every customer type"
    ended = await answer(
        client,
        db,
        case,
        declined,
        "terminate",
        note="Credit declined",
    )
    assert ended.status_code == 200, ended.text
    await settle(db, case)
    assert await case_status(db, case) == "cancelled"
