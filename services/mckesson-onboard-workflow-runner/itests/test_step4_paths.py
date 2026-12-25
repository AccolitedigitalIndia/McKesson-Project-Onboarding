"""Step 4 of flow v2.4: the paths around the happy one (a Credit decline that Sales overrides, the
signing packets that are sent once, who gets a signing task, the handoff milestones).

Uses the helpers of ``test_workflow_v2`` and ``test_step5_6_first_order``, and runs everything in
one rolled-back transaction with the controller, the executor and the simulated adapters.
"""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest
from mckesson_db.access import tenant_scope
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.visibility import Viewer, scope_condition, task_condition
from itests.helpers import client, db, event, post, settle, step_status  # noqa: F401  (fixtures)
from itests.test_step5_6_first_order import (
    close_the_case,
    finish_the_rest_of_step_4,
    send,
    unlock,
)
from itests.test_workflow_v2 import (  # noqa: F401  (fixtures)
    AP_ROLE,
    CREDIT_REVIEW,
    CREDIT_SIGN,
    CREDIT_SIGNERS,
    GPO_SIGN,
    GPO_SIGNERS,
    answer,
    both_teams_done,
    case_status,
    credit_reviewed,
    doc_state,
    hibcc_has_a_hin,
    open_tasks,
    outbox_calls,
    rows,
    run_no,
    signing_roles,
    titled,
    upload,
)

DECLINED = "Credit declined: Sales is told and decides"


async def override(client: httpx.AsyncClient, db: AsyncConnection, case: str) -> None:  # noqa: F811
    """Sales overrides a Credit decline. The Continue answer is offered only when the setting
    ``credit_decline_override_enabled`` is on (off for every customer type in v2.4), so the tests
    send the event the answer raises."""
    event = "command_center.credit.decline_overridden"
    await send(client, db, case, event, {"onboarding_id": case})


async def to_gpo_signed(client: httpx.AsyncClient, db: AsyncConnection, case: str) -> None:  # noqa: F811
    """The SAP number is in, GPO reviewed and the customer signed the three GPO documents."""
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
    for doc in ("gpo_enrollment_form", "declaration_merck", "declaration_pfizer"):
        await upload(client, db, case, doc)


# ---------------------------------------------------------------- a decline that Sales overrides
async def test_a_credit_decline_that_sales_overrides_lets_the_case_complete(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await both_teams_done(client, db, "f4-override-1")
    assert (await answer(client, db, case, CREDIT_REVIEW, "declined")).status_code == 200
    await settle(db, case)
    assert titled(await open_tasks(db, case), DECLINED)
    await override(client, db, case)

    status = await step_status(db, case)
    assert status["S41"] == "done"
    assert status["S42"] == "done", "there is no Credit packet to sign after an override"
    tasks = await open_tasks(db, case)
    assert CREDIT_SIGN not in tasks
    assert not titled(tasks, "Credit approved"), "an override is not an approval: no notice"
    assert "docusign.send_prefilled_form" not in await outbox_calls(db, case)
    assert status["S48"] == "done", "Customer Success starts once Credit is green, an override too"

    await to_gpo_signed(client, db, case)
    assert titled(await open_tasks(db, case), "Customer Success: read"), (
        "the read-only task exists although no Credit packet was ever signed"
    )
    await send(client, db, case, "salesforce.pricing.approved", {"onboarding_id": case})
    assert (await answer(client, db, case, "MDM: review and create", "created")).status_code == 200
    await settle(db, case)
    assert (await step_status(db, case))["S05"] == "started"
    await unlock(client, db, case)
    await finish_the_rest_of_step_4(client, db, case)
    await close_the_case(client, db, case)
    assert await case_status(db, case) == "complete"


async def test_a_late_credit_review_answer_after_an_override_does_not_block_the_case(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    """The override wins. If Command Center still sends ``credit.reviewed`` afterwards, S42
    (already done) stays done, no Credit packet is sent, and the Customer Success task is
    still there (``credit_paper_done`` does not wait for a signature that nobody can give)."""
    case = await both_teams_done(client, db, "f4-override-late-1")
    assert (await answer(client, db, case, CREDIT_REVIEW, "declined")).status_code == 200
    await settle(db, case)
    await override(client, db, case)
    assert (await step_status(db, case))["S42"] == "done"

    await send(client, db, case, "command_center.credit.reviewed", {"onboarding_id": case})
    assert (await step_status(db, case))["S42"] == "done"
    assert CREDIT_SIGN not in await open_tasks(db, case)
    assert "docusign.send_prefilled_form" not in await outbox_calls(db, case)

    await to_gpo_signed(client, db, case)
    assert titled(await open_tasks(db, case), "Customer Success: read")


async def test_an_override_then_a_late_failure_a_retry_and_a_review_does_not_block_the_case(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    """The override sticks through ``credit.retry`` (the seed does not forget it): S42 was finished
    by the override and the engine never re-opens a done step, so forgetting the override would
    leave ``credit_paper_done`` false with nothing left to sign."""
    case = await both_teams_done(client, db, "f4-override-retry-1")
    assert (await answer(client, db, case, CREDIT_REVIEW, "declined")).status_code == 200
    await settle(db, case)
    await override(client, db, case)
    assert (await step_status(db, case))["S42"] == "done"

    await send(client, db, case, "command_center.credit.failed", {"onboarding_id": case})
    await send(client, db, case, "command_center.credit.retry", {"onboarding_id": case})
    await send(client, db, case, "command_center.credit.reviewed", {"onboarding_id": case})
    assert (await step_status(db, case))["S42"] == "done"
    assert CREDIT_SIGN not in await open_tasks(db, case)
    assert "docusign.send_prefilled_form" not in await outbox_calls(db, case)

    await to_gpo_signed(client, db, case)
    assert titled(await open_tasks(db, case), "Customer Success: read")


async def test_a_review_answer_and_an_override_seen_in_one_pass_queue_no_signing_work(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    """``credit.reviewed`` and the override reach the controller together, before S42 ever starts:
    S42 is done at once (``credit_paper_done``), so its actions (packet, customer tasks) must not
    fire on the ``credit_reviewed`` fact."""
    case = await both_teams_done(client, db, "f4-override-same-pass-1")
    assert (await answer(client, db, case, CREDIT_REVIEW, "declined")).status_code == 200
    await settle(db, case)
    assert (  # no settle between the two: both are pending in the same pass
        await post(client, event("command_center.credit.reviewed", {"onboarding_id": case}))
    ).status_code == 202
    await override(client, db, case)

    assert (await step_status(db, case))["S42"] == "done"
    assert CREDIT_SIGN not in await open_tasks(db, case)
    assert "docusign.send_prefilled_form" not in await outbox_calls(db, case)


# ---------------------------------------------------------------- the packets are sent once
def invalid(*bad: str) -> Any:
    async def check(self: Any, document_type: str) -> bool:
        return document_type not in bad

    return check


async def test_a_failed_signature_check_does_not_send_the_signing_packets_again(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    case = await credit_reviewed(client, db, "f4-resend-1")
    assert (await outbox_calls(db, case)).count("docusign.send_prefilled_form") == 1
    with monkeypatch.context() as m:
        m.setattr(
            "app.adapters.signatures.SimulatedSignatureClient.check", invalid("personal_guarantee")
        )
        await upload(client, db, case, "credit_application")
        await upload(client, db, case, "personal_guarantee")
    assert await run_no(db, case, "S42") == 2, "the step restarted to check the signature again"
    assert (await outbox_calls(db, case)).count("docusign.send_prefilled_form") == 1
    await upload(client, db, case, "personal_guarantee")
    assert (await step_status(db, case))["S42"] == "done"

    await to_gpo_signed_with_one_failure(client, db, case, monkeypatch)
    calls = await outbox_calls(db, case)
    assert calls.count("docusign.send_prefilled_form") == 2, "one Credit packet, one GPO packet"
    assert calls.count("docusign.send_declarations") == 1
    assert await run_no(db, case, "S45") == 2
    assert (await step_status(db, case))["S45"] == "done"


async def to_gpo_signed_with_one_failure(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    case: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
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
    with monkeypatch.context() as m:
        m.setattr(
            "app.adapters.signatures.SimulatedSignatureClient.check", invalid("declaration_pfizer")
        )
        for doc in ("gpo_enrollment_form", "declaration_merck", "declaration_pfizer"):
            await upload(client, db, case, doc)
    await upload(client, db, case, "declaration_pfizer")  # signed again: DocuSign confirms


# ---------------------------------------------------------------- who gets a signing task
async def test_each_signer_persona_with_a_role_gets_the_same_signing_task(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    """Flow v2.3 (Q11): any one of the listed signers can sign. The primary user and the team's
    own role each get the task (same title); the first to finish closes it for the others."""
    case = await credit_reviewed(client, db, "f4-sign-1")
    assert await signing_roles(db, case, CREDIT_SIGN) == CREDIT_SIGNERS
    await to_gpo_signed_up_to_the_task(client, db, case)
    assert await signing_roles(db, case, GPO_SIGN) == GPO_SIGNERS


async def to_gpo_signed_up_to_the_task(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    case: str,
) -> None:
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


async def titles_seen(db: AsyncConnection, case: str, viewer: Viewer) -> set[str]:  # noqa: F811
    """The open tasks of the case the viewer may list, by the same rules the task routes use."""
    scope_sql, scope_params = scope_condition(viewer)
    task_sql, task_params = task_condition(viewer)
    found = await db.execute(
        text(
            "SELECT t.title FROM runtime.task t "
            "JOIN runtime.onboarding_case c ON c.uid = t.onboarding_case_uid "
            f"WHERE c.uid = :case AND t.status IN ('open', 'in_progress') AND {scope_sql} "
            f"AND {task_sql}"
        ),
        {"case": uuid.UUID(case), **scope_params, **task_params},
    )
    return {str(r[0]) for r in found}


async def test_the_signing_task_is_one_a_primary_user_can_list_and_other_roles_cannot(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    """Through the task visibility rules, not around them (the other tests answer as the dev
    client, which sees everything)."""
    case = await credit_reviewed(client, db, "f4-sign-3")
    owning = (
        await db.execute(
            text("SELECT owning_tenant_uid FROM runtime.onboarding_case WHERE uid = :case"),
            {"case": uuid.UUID(case)},
        )
    ).scalar_one()
    scope = tenant_scope([uuid.UUID(str(owning))])

    def person(*roles: str) -> Viewer:
        return Viewer(uid=uuid.uuid4(), roles=frozenset(roles), scope=scope)

    assert CREDIT_SIGN in await titles_seen(db, case, person("primary"))
    assert CREDIT_SIGN not in await titles_seen(db, case, person("secondary"))
    assert CREDIT_SIGN not in await titles_seen(db, case, person("credit.specialist"))
    assert CREDIT_SIGN in await titles_seen(db, case, person("external.accounts_payable"))


async def test_a_user_of_another_tenant_or_of_none_does_not_see_the_signing_task(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    """ADR-0008: the primary role alone is not enough. The viewer must also be in the case's
    tenant: a primary user of tenant B, and one who belongs to no tenant, see no task of it."""
    case = await credit_reviewed(client, db, "f4-sign-4")
    owning = (
        await db.execute(
            text("SELECT owning_tenant_uid FROM runtime.onboarding_case WHERE uid = :case"),
            {"case": uuid.UUID(case)},
        )
    ).scalar_one()
    inside = Viewer(
        uid=uuid.uuid4(),
        roles=frozenset({"primary"}),
        scope=tenant_scope([uuid.UUID(str(owning))]),
    )
    other_tenant = Viewer(
        uid=uuid.uuid4(), roles=frozenset({"primary"}), scope=tenant_scope([uuid.uuid4()])
    )
    no_tenant = Viewer(uid=uuid.uuid4(), roles=frozenset({"primary"}), scope=tenant_scope([]))

    assert CREDIT_SIGN in await titles_seen(db, case, inside)
    assert await titles_seen(db, case, other_tenant) == set()
    assert await titles_seen(db, case, no_tenant) == set()


# ---------------------------------------------------------------- the handoff milestones
async def milestones(client: httpx.AsyncClient, case: str) -> dict[str, dict[str, bool]]:  # noqa: F811
    response = await client.get(f"/onboardings/{case}/milestones")
    assert response.status_code == 200, response.text
    return {
        fn["key"]: {m["key"]: m["done"] for m in fn["milestones"]}
        for fn in response.json()["functions"]
    }


async def test_the_handoff_milestones_follow_the_facts_of_the_case(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await both_teams_done(client, db, "f4-milestones-1")
    found = await milestones(client, case)
    credit = found["credit"]
    assert credit["intake_complete"] and credit["credit_documents_received"]
    assert credit["ready_for_credit_review"]
    assert not credit["credit_review_in_progress"] and not credit["credit_decision_complete"]

    assert (await answer(client, db, case, CREDIT_REVIEW, "reviewed")).status_code == 200
    await settle(db, case)
    credit = (await milestones(client, case))["credit"]
    assert credit["credit_review_in_progress"] and not credit["credit_decision_complete"]
    for doc in ("credit_application", "personal_guarantee"):
        await upload(client, db, case, doc)
    assert (await milestones(client, case))["credit"]["credit_decision_complete"]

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
    for doc in ("gpo_enrollment_form", "declaration_merck", "declaration_pfizer"):
        await upload(client, db, case, doc)
    await send(client, db, case, "salesforce.pricing.approved", {"onboarding_id": case})
    found = await milestones(client, case)
    assert found["gpo_enrollment"]["gpo_enrollment_complete"]
    assert not found["gpo_enrollment"]["manufacturer_responses_received"]
    assert found["mdm_account_setup"]["pricing_complete"]
    assert not found["mdm_account_setup"]["ordering_block_removed"]

    assert (await answer(client, db, case, "Manufacturer declaration review", "pass")).status_code
    await settle(db, case)
    assert (await answer(client, db, case, "MDM: review and create", "created")).status_code == 200
    await settle(db, case)
    await unlock(client, db, case)
    found = await milestones(client, case)
    assert all(found["gpo_enrollment"].values())
    assert all(found["mdm_account_setup"].values())


async def test_an_overridden_decline_completes_the_credit_decision_milestone(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    case = await both_teams_done(client, db, "f4-milestones-2")
    assert (await answer(client, db, case, CREDIT_REVIEW, "declined")).status_code == 200
    await settle(db, case)
    credit = (await milestones(client, case))["credit"]
    assert credit["credit_review_in_progress"] and not credit["credit_decision_complete"]
    await override(client, db, case)
    assert (await milestones(client, case))["credit"]["credit_decision_complete"]


# ---------------------------------------------------------------- a check DocuSign cannot answer
async def test_a_signature_check_answered_with_error_is_refused_and_changes_nothing(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    """``error`` is not a status of ``docusign.signature.checked`` (the simulated client never gives
    it, and no task offers it): the event is refused (422 ``invalid_status``), the document stays
    as it was and the signing task stays open. TODO(adapter): the real DocuSign client must map
    its own failures to a retry or a task for the team lead; until then this pins that ``error``
    is not accepted."""
    case = await credit_reviewed(client, db, "f4-error-1")
    await upload(client, db, case, "credit_application")
    body = event(
        "docusign.signature.checked",
        {"onboarding_id": case},
        status="error",
        data={"document_type": "credit_application"},
    )
    response = await post(client, body)
    assert response.status_code == 422, response.text
    assert "invalid_status" in response.text
    assert "status must be one of: passed, failed" in response.text
    await settle(db, case)
    assert await doc_state(db, case, "credit_application") == ("passed", True)
    assert (await step_status(db, case))["S42"] == "started"
    assert CREDIT_SIGN in await open_tasks(db, case)


# ------------------------------------------------------------ Technology and Customer Success send
async def test_customer_success_gets_a_send_and_a_read_only_task_after_credit_is_green(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    """Flow v2.4: Customer Center access is requested by the system once Credit is green (the
    customer does nothing and does not wait for the signed paperwork). The system sends the setup
    and training information (a mock, once), the step is done, and the team has a read-only task.
    Technology gets the same: a send and a read-only task, after Credit."""
    case = await credit_reviewed(client, db, "v24-cs-1")
    assert "customer_success.send_setup_info" not in await outbox_calls(db, case)
    for doc in ("credit_application", "personal_guarantee"):
        await upload(client, db, case, doc)
    calls = await outbox_calls(db, case)
    assert calls.count("customer_success.send_setup_info") == 1
    assert calls.count("technology.send_setup_info") == 1
    status = await step_status(db, case)
    assert status["S47"] == "done" and status["S48"] == "done"
    tasks = await open_tasks(db, case)
    assert titled(tasks, "Customer Success: read") and titled(tasks, "Technology: read")
    assert not titled(tasks, "Request Customer Center")
    assert not titled(tasks, "Activate the customer")


async def test_credit_exception_opens_an_owner_task_and_resolving_it_restarts_review(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    hibcc_has_a_hin: None,  # noqa: F811
) -> None:
    """Flow v2.4 exception path: "Needs more information (exception)" gives the case owner a task;
    "Resolved: send the work back to Credit" restarts the Credit review."""
    case = await both_teams_done(client, db, "f4-credit-exception-1")
    assert (await answer(client, db, case, CREDIT_REVIEW, "exception")).status_code == 200
    await settle(db, case)
    tasks = await open_tasks(db, case)
    assert titled(tasks, "Credit needs more information")
    assert not titled(tasks, CREDIT_REVIEW)

    await send(client, db, case, "command_center.credit.resolved", {"onboarding_id": case})
    tasks = await open_tasks(db, case)
    assert not titled(tasks, "Credit needs more information")
    assert titled(tasks, CREDIT_REVIEW)
