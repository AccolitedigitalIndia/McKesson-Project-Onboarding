"""The documents a step needs, from the request to the verified document.

An onboarding is driven to S06 (Customer intake), which needs the documents the (mock) rule
``required_documents`` gives. Then, with the events that would arrive: the customer uploads, the
scan answers, the check passes or fails, a person reviews a failure. Each step is the controller
deciding (``evaluate_onboarding`` with the mock rules) and the executor sending (``scan_outbox``).

Uses the fixtures of ``test_event_api``: a published workflow, each test in a rolled-back savepoint.
"""

from __future__ import annotations

import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession, async_sessionmaker

from app.adapters.factory import default_adapters
from app.clients import ServiceClients
from app.executor.factory import default_factory as default_senders
from app.executor.outbox import scan_outbox
from app.executor.services import ExecutorServices
from app.repository.view import ViewRepository
from app.rules.mock import MockRules
from app.runtime.actions import default_factory as default_actions
from app.runtime.evaluation import evaluate_onboarding
from app.runtime.inbox import pending_events
from itests.test_evaluation import begin, rows, step_status
from itests.test_event_api import (  # noqa: F401  (fixtures)
    event,
    one,
    post,
)

pytestmark = pytest.mark.skip(
    reason="the documents step (Step 4) of the V2 flow is not built yet; port these when it is"
)


async def decide(db: AsyncConnection, case: str) -> None:  # noqa: F811
    """One evaluation of the onboarding, with the mock rules, as the controller runs it."""
    async with AsyncSession(bind=db, join_transaction_mode="create_savepoint") as session:
        events = await pending_events(session, uuid.UUID(case))
        await evaluate_onboarding(session, uuid.UUID(case), events, MockRules())
        await session.commit()


async def send(db: AsyncConnection) -> int:  # noqa: F811
    """The executor sends everything that is due (the adapters are the simulated ones)."""
    sessions = async_sessionmaker(
        bind=db, join_transaction_mode="create_savepoint", expire_on_commit=False
    )
    services = ExecutorServices(
        adapters=default_adapters("simulated", ServiceClients.unconnected()),
        event_actions=default_actions(),
    )
    result = await scan_outbox(sessions, default_senders(), services)
    return len(result.uids)


async def at_intake(client: httpx.AsyncClient, db: AsyncConnection, opportunity: str) -> str:  # noqa: F811
    """An onboarding whose S06 has started: contact approved, launched, the customer signed in."""
    case = await begin(client, opportunity)
    await decide(db, case)
    for kind, status in (
        ("command_center.contact.decided", "approved"),
        ("command_center.launch.confirmed", None),
        ("portal.customer.signed_in", None),
    ):
        extra: dict[str, Any] = {"status": status} if status else {}
        assert (
            await post(client, event(kind, {"onboarding_id": case}, **extra))
        ).status_code == 202
        await decide(db, case)
    assert (await step_status(db, case))["S06"] == "started"
    return case


async def wanted(db: AsyncConnection, case: str) -> list[str]:  # noqa: F811
    """The document types the customer type is asked for."""
    customer_type = await one(
        db,
        "SELECT ct.customer_type_key FROM runtime.onboarding_case c "
        f"JOIN config.customer_type ct ON ct.uid = c.customer_type_uid WHERE c.uid = '{case}'",
    )
    return list(MockRules.required_documents(customer_type))


async def tasks(db: AsyncConnection, case: str, queue: str) -> list[tuple[Any, ...]]:  # noqa: F811
    return await rows(
        db,
        "SELECT t.context->>'Document type', t.title, t.status, t.outcome FROM runtime.task t "
        "JOIN config.queue q ON q.uid = t.queue_uid "
        f"WHERE t.onboarding_case_uid = '{case}' AND q.queue_key = '{queue}' "
        "AND t.context ? 'Document type' "  # the upload requests, not the signing task
        "ORDER BY t.context->>'Document type', t.created_at",
    )


async def upload(
    client: httpx.AsyncClient,  # noqa: F811
    case: str,
    document: str,
    file_name: str,
) -> httpx.Response:
    return await client.post(
        "/documents/upload",
        json={"onboarding_id": case, "document_type": document, "file_name": file_name},
    )


async def document(db: AsyncConnection, case: str, key: str) -> tuple[Any, ...]:  # noqa: F811
    found = await rows(
        db,
        "SELECT version_no, scan_status, validation_status, is_current FROM "
        f"runtime.onboarding_case_document WHERE onboarding_case_uid = '{case}' "
        f"AND document_key = '{key}' ORDER BY version_no DESC",
    )
    return found[0]


# --------------------------------------------------------------------------- the request
async def test_a_started_intake_asks_the_customer_for_each_required_document_once(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await at_intake(client, db, "006-doc-1")
    await send(db)
    needed = await wanted(db, case)
    assert needed, "the mock rule gives the customer type some documents"
    asked = await tasks(db, case, "customer_documents")
    assert [t[0] for t in asked] == sorted(needed)
    assert all(t[1].startswith("Upload ") and t[2] == "open" for t in asked)
    await decide(db, case)
    await send(db)
    assert len(await tasks(db, case, "customer_documents")) == len(needed), "not asked again"


async def test_the_task_carries_the_upload_link(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await at_intake(client, db, "006-doc-2")
    await send(db)
    link = await one(
        db,
        "SELECT t.context->>'Upload link' FROM runtime.task t "
        f"WHERE t.onboarding_case_uid = '{case}' AND t.context->>'Document type' = 'w_9'",
    )
    assert link == f"/documents/upload?onboarding_id={case}&document_type=w_9"


# --------------------------------------------------------------------------- the upload
async def test_an_upload_keeps_the_document_scans_it_and_completes_the_request(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await at_intake(client, db, "006-doc-3")
    await send(db)
    response = await upload(client, case, "w_9", "w9.pdf")
    assert response.status_code == 201, response.text
    assert response.json()["scan"] == "clean" and response.json()["requests_completed"] == 1
    assert await document(db, case, "w_9") == (1, "clean", "pending", True)
    assert ("w_9", "Upload W-9", "done", "uploaded") in await tasks(db, case, "customer_documents")


async def test_an_upload_for_an_unknown_onboarding_or_type_is_refused(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await at_intake(client, db, "006-doc-4")
    assert (await upload(client, str(uuid.uuid4()), "w_9", "w9.pdf")).status_code == 404
    assert (await upload(client, case, "no_such_type", "w9.pdf")).status_code == 422
    assert (await upload(client, case, "w_9", "../w9.pdf")).status_code == 422, "a path"


# --------------------------------------------------------------------------- the check
async def test_a_clean_document_is_checked_and_a_good_one_is_verified(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await at_intake(client, db, "006-doc-5")
    await send(db)
    assert (await upload(client, case, "w_9", "w9.pdf")).status_code == 201
    await decide(db, case)
    checks = await rows(
        db,
        "SELECT status, payload->'inputs'->>'document_type' FROM runtime.outbox_action "
        f"WHERE onboarding_case_uid = '{case}' AND payload->>'operation' = "
        "'document_ai.validate_document'",
    )
    assert checks == [("pending", "w_9")]
    await send(db)  # the check runs and raises its answer
    await decide(db, case)
    assert await document(db, case, "w_9") == (1, "clean", "passed", True)
    await send(db)
    await decide(db, case)
    assert not await rows(
        db,
        "SELECT 1 FROM runtime.outbox_action "
        f"WHERE onboarding_case_uid = '{case}' AND idempotency_key LIKE '%doc-review:w_9%'",
    ), "a verified document needs nobody"


async def test_a_failed_check_makes_a_task_for_a_person_who_resolves_it(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await at_intake(client, db, "006-doc-6")
    await send(db)
    assert (await upload(client, case, "w_9", "bad_scan.pdf")).status_code == 201
    await decide(db, case)
    await send(db)
    await decide(db, case)
    assert await document(db, case, "w_9") == (1, "clean", "discrepancy", True)
    await send(db)
    (review,) = await tasks(db, case, "document_review")
    assert review[0] == "w_9" and review[1] == "Review the failed check of W-9"
    task_id = await one(
        db,
        "SELECT t.uid FROM runtime.task t JOIN config.queue q ON q.uid = t.queue_uid "
        f"WHERE t.onboarding_case_uid = '{case}' AND q.queue_key = 'document_review'",
    )
    approved = await client.post(f"/tasks/{task_id}/approve", json={"actor": "reviewer"})
    assert approved.status_code == 200, approved.text
    await decide(db, case)
    assert await document(db, case, "w_9") == (1, "clean", "resolved", True)
    assert (
        await one(
            db,
            "SELECT reviewed_by FROM runtime.onboarding_case_document "
            f"WHERE onboarding_case_uid = '{case}' AND document_key = 'w_9'",
        )
        == "reviewer"
    )


async def test_an_infected_file_is_asked_for_again_and_a_second_upload_is_version_two(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await at_intake(client, db, "006-doc-7")
    await send(db)
    first = await upload(client, case, "w_9", "virus.pdf")
    assert first.json()["scan"] == "infected"
    await decide(db, case)
    await send(db)
    assert [t[2] for t in await tasks(db, case, "customer_documents") if t[0] == "w_9"] == [
        "done",
        "open",
    ], "a new request for the same document"
    assert (await upload(client, case, "w_9", "w9.pdf")).json()["version_no"] == 2
    assert await document(db, case, "w_9") == (2, "clean", "pending", True)
    assert (
        await one(
            db,
            "SELECT count(*) FROM runtime.onboarding_case_document "
            f"WHERE onboarding_case_uid = '{case}' AND document_key = 'w_9' AND is_current",
        )
        == 1
    )


# --------------------------------------------------------------------------- the screen
async def test_the_test_screen_shows_where_each_required_document_stands(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await at_intake(client, db, "006-doc-8")
    await send(db)
    assert (await upload(client, case, "w_9", "w9.pdf")).status_code == 201
    async with AsyncSession(bind=db, join_transaction_mode="create_savepoint") as session:
        from mckesson_db.access import TenantScope

        from app.console.service import workflow_detail

        everything = TenantScope(everything=True, tenant_uids=frozenset())
        detail = await workflow_detail(
            ViewRepository(session), uuid.UUID(case), MockRules(), scope=everything
        )
    stages = {d.key: d.status for d in detail.required_documents}
    assert stages["w_9"] == "checking"
    assert set(stages) == set(await wanted(db, case))
    assert all(d.needed_by == ["S06"] for d in detail.required_documents)


# --------------------------------------------------------------------------- the signature
SIGN = "Sign the credit application"


async def sign_task(db: AsyncConnection, case: str) -> tuple[Any, ...]:  # noqa: F811
    found = await rows(
        db,
        "SELECT t.uid, t.status, t.completion_event_type, "
        "t.completion_event_data->>'document_type' "
        f"FROM runtime.task t WHERE t.onboarding_case_uid = '{case}' AND t.title = '{SIGN}'",
    )
    assert len(found) == 1, found
    return found[0]


async def test_a_started_intake_asks_the_customer_to_sign_the_credit_application(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await at_intake(client, db, "006-doc-sign-1")
    await send(db)
    _, status, event_type, document_type = await sign_task(db, case)
    assert (status, event_type, document_type) == (
        "open",
        "docusign.envelope.completed",
        "credit_application",
    )


async def test_approving_the_signing_task_marks_the_document_signed_and_runs_s10(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await at_intake(client, db, "006-doc-sign-2")
    await send(db)
    assert "S10" not in await step_status(db, case)
    uid = (await sign_task(db, case))[0]
    approved = await client.post(f"/tasks/{uid}/approve", json={"actor": "test"})
    assert approved.status_code == 200, approved.text
    signed = await rows(
        db,
        "SELECT version_no, scan_status, validation_status, signed_at IS NOT NULL "
        "FROM runtime.onboarding_case_document "
        f"WHERE onboarding_case_uid = '{case}' AND document_key = 'credit_application' "
        "AND is_current",
    )
    assert signed == [(1, "clean", "passed", True)], "made by the signature: DocuSign is the source"
    await decide(db, case)
    status = await step_status(db, case)
    # S10 queues the package and the credit task when it starts, and is done at once: its work is
    # to put the package in the queue and notify the person (not to wait for the task)
    assert status["S10"] == "done" and status["S11"] == "started"
    queued = await rows(
        db,
        "SELECT o.action_type, coalesce(o.payload->>'queue', o.payload->>'template', '') "
        "FROM runtime.outbox_action o JOIN runtime.workflow_step_instance i "
        "ON i.uid = o.workflow_step_instance_uid JOIN config.workflow_step s "
        f"ON s.uid = i.workflow_step_uid WHERE o.onboarding_case_uid = '{case}' AND s.code = 'S10' "
        "ORDER BY 1, 2",
    )
    assert ("create_task", "credit") in queued and ("create_task", "getpaid") in queued
    assert ("send_notice", "credit_package_ready") in queued, "the notice is S10's on_done action"


async def test_signing_a_document_that_was_uploaded_signs_that_version(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await at_intake(client, db, "006-doc-sign-3")
    await send(db)
    assert (await upload(client, case, "credit_application", "app.pdf")).status_code == 201
    uid = (await sign_task(db, case))[0]
    assert (await client.post(f"/tasks/{uid}/approve", json={"actor": "test"})).status_code == 200
    found = await rows(
        db,
        "SELECT version_no, signed_at IS NOT NULL, file_ref FROM runtime.onboarding_case_document "
        f"WHERE onboarding_case_uid = '{case}' AND document_key = 'credit_application'",
    )
    assert found == [(1, True, "mock://app.pdf")], "the same version, signed; no second one"


async def test_a_signed_event_for_an_unknown_document_type_is_refused(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await at_intake(client, db, "006-doc-sign-4")
    refused = await post(
        client,
        event(
            "docusign.envelope.completed",
            {"onboarding_id": case},
            data={"document_type": "no_such_type"},
        ),
    )
    assert refused.status_code == 422


async def test_the_manufacturers_response_is_kept_as_a_received_document(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await at_intake(client, db, "006-doc-recv-1")
    accepted = await post(
        client,
        event("manufacturer.declaration.responded", {"onboarding_id": case}, status="accepted"),
    )
    assert accepted.status_code == 202, accepted.text
    await decide(db, case)
    found = await rows(
        db,
        "SELECT version_no, scan_status, validation_status, file_ref "
        "FROM runtime.onboarding_case_document "
        f"WHERE onboarding_case_uid = '{case}' AND document_key = 'manufacturer_response' "
        "AND is_current",
    )
    assert found == [(1, "clean", "passed", "mock://received-manufacturer_response-accepted")], (
        "from the manufacturer: nothing to scan or check here"
    )
