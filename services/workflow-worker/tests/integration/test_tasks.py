"""Tasks: the table is written through ``TaskRepository``, the API lists and approves them.

Uses the fixtures of ``test_event_api``: a published workflow, each test in a rolled-back
savepoint.
"""

from __future__ import annotations

import uuid
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from app.repository.tasks import TaskRepository
from tests.integration.test_evaluation import begin, evaluate, rows, step_status
from tests.integration.test_event_api import (  # noqa: F401  (fixtures)
    build_client,
    client,
    db,
    event,
    one,
    post,
    published,
)

CONTACT_DECIDED = "command_center.contact.decided"


async def make_task(
    db: AsyncConnection,  # noqa: F811
    case: str,
    *,
    event_type: str | None = CONTACT_DECIDED,
    queue: str = "sales_ops",
) -> str:
    async with AsyncSession(bind=db, join_transaction_mode="create_savepoint") as session:
        uid = await TaskRepository(session).create(
            uuid.UUID(case),
            queue,
            "Approve the primary contact",
            context={"Tenant": "Patel Ophthalmology"},
            completion_event_type=event_type,
        )
        await session.commit()
    return str(uid)


def approve_body(**extra: Any) -> dict[str, Any]:
    return {"actor": "a.shah", **extra}


async def test_a_task_is_listed_with_its_queue_context_and_onboarding(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-task-1")
    task = await make_task(db, case)
    listed = (await client.get("/tasks", params={"onboarding_id": case})).json()
    assert len(listed) == 1
    got = listed[0]
    assert got["task_id"] == task and got["onboarding_id"] == case
    assert got["opportunity_id"] == "006-task-1" and got["queue"] == "sales_ops"
    assert got["title"] == "Approve the primary contact"
    assert got["context"] == {"Tenant": "Patel Ophthalmology"}
    assert got["status"] == "open" and got["priority"] >= 1 and got["outcome"] is None
    assert got["completion_event_type"] == CONTACT_DECIDED


async def test_the_list_takes_a_status_and_an_onboarding(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    first, second = await begin(client, "006-task-2"), await begin(client, "006-task-3")
    done = await make_task(db, first, event_type=None)
    await make_task(db, second)
    assert (await client.post(f"/tasks/{done}/approve", json=approve_body())).status_code == 200
    open_ids = {t["onboarding_id"] for t in (await client.get("/tasks")).json()}
    assert second in open_ids and first not in open_ids, "a done task is not open"
    finished = (
        await client.get("/tasks", params={"status": "done", "onboarding_id": first})
    ).json()
    assert [t["task_id"] for t in finished] == [done]
    assert (await client.get("/tasks", params={"status": "nope"})).status_code == 422


async def test_approving_completes_the_task_and_raises_the_completion_event(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-task-4")
    task = await make_task(db, case)
    response = await client.post(f"/tasks/{task}/approve", json=approve_body(note="Known customer"))
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["task"]["status"] == "done" and body["task"]["outcome"] == "approved"
    assert body["task"]["completed_by"] == "a.shah" and body["task"]["completed_at"]
    assert body["event"]["status"] == "accepted"
    assert body["event"]["onboarding_case_uid"] == case
    stored = await rows(
        db,
        "SELECT status, outcome, completed_by, completion_note FROM runtime.task "
        f"WHERE uid = '{task}'",
    )
    assert stored == [("done", "approved", "a.shah", "Known customer")]
    decision = await rows(
        db,
        "SELECT kind, outcome, decided_by FROM runtime.onboarding_case_decision "
        f"WHERE onboarding_case_uid = '{case}' AND is_current",
    )
    assert decision == [("contact_approval", "approved", "a.shah")]
    raised = await rows(
        db,
        "SELECT event_type, status, dedupe_key FROM runtime.event_inbox "
        f"WHERE onboarding_case_uid = '{case}' AND event_type = '{CONTACT_DECIDED}'",
    )
    assert raised == [(CONTACT_DECIDED, "new", f"task:{task}:approved")]


async def test_approving_the_contact_task_finishes_step_s21_once_the_controller_runs(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-task-5")
    await evaluate(db, case)
    assert (await step_status(db, case))["S21"] == "started"
    task = await make_task(db, case)
    assert (await client.post(f"/tasks/{task}/approve", json=approve_body())).status_code == 200
    await evaluate(db, case)
    assert (await step_status(db, case))["S21"] == "started", "it waits for the invitation too"
    sent = {
        "event_type": "okta.invitation.sent",
        "dedupe_key": "test-tasks-invitation-5",
        "subject": {"onboarding_id": case},
    }
    assert (await client.post("/events", json=sent)).status_code == 202
    await evaluate(db, case)
    assert (await step_status(db, case))["S21"] == "done"


async def test_a_task_cannot_be_approved_twice(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-task-6")
    task = await make_task(db, case)
    assert (await client.post(f"/tasks/{task}/approve", json=approve_body())).status_code == 200
    again = await client.post(f"/tasks/{task}/approve", json=approve_body(actor="someone.else"))
    assert again.status_code == 409 and again.json()["error"]["code"] == "task_not_open"
    assert (
        await one(
            db,
            "SELECT count(*) FROM runtime.event_inbox "
            f"WHERE onboarding_case_uid = '{case}' AND event_type = '{CONTACT_DECIDED}'",
        )
        == 1
    ), "no second event"
    assert await one(db, f"SELECT completed_by FROM runtime.task WHERE uid = '{task}'") == "a.shah"


async def test_a_task_with_no_completion_event_is_just_done(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-task-7")
    task = await make_task(db, case, event_type=None)
    body = (await client.post(f"/tasks/{task}/approve", json=approve_body())).json()
    assert body["task"]["status"] == "done" and body["event"] is None


async def test_an_event_that_takes_no_status_is_raised_without_one(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-task-8a")
    task = await make_task(db, case, event_type="portal.customer.signed_in")  # takes no status
    response = await client.post(f"/tasks/{task}/approve", json=approve_body())
    assert response.status_code == 200, response.text
    assert await one(db, f"SELECT status FROM runtime.task WHERE uid = '{task}'") == "done"
    assert (
        await one(
            db,
            "SELECT count(*) FROM runtime.event_inbox "
            f"WHERE onboarding_case_uid = '{case}' AND event_type = 'portal.customer.signed_in' "
            "AND payload->>'status' IS NULL",
        )
        == 1
    )


async def test_an_event_that_takes_statuses_but_not_approved_refuses_the_approval_and_keeps_nothing(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-task-8")
    task = await make_task(db, case, event_type="document_ai.document.checked")
    response = await client.post(f"/tasks/{task}/approve", json=approve_body())
    assert response.status_code == 422
    assert await one(db, f"SELECT status FROM runtime.task WHERE uid = '{task}'") == "open"
    assert (
        await one(
            db,
            "SELECT count(*) FROM runtime.event_inbox "
            f"WHERE onboarding_case_uid = '{case}' AND event_type = 'document_ai.document.checked'",
        )
        == 0
    )


async def test_an_unknown_task_and_a_bad_body_are_refused(
    client: httpx.AsyncClient,  # noqa: F811
) -> None:
    missing = await client.post(f"/tasks/{uuid.uuid4()}/approve", json=approve_body())
    assert missing.status_code == 404 and missing.json()["error"]["code"] == "task_not_found"
    assert (await client.post(f"/tasks/{uuid.uuid4()}/approve", json={})).status_code == 422
    extra = await client.post(f"/tasks/{uuid.uuid4()}/approve", json={"actor": "a", "x": 1})
    assert extra.status_code == 422


async def test_the_task_api_needs_the_service_token(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db, service_token="s3cret-token-of-24-chars-ok") as c:
        assert (await c.get("/tasks")).status_code == 401
        assert (
            await c.post(f"/tasks/{uuid.uuid4()}/approve", json=approve_body())
        ).status_code == 401
        ok = await c.get("/tasks", headers={"X-Service-Token": "s3cret-token-of-24-chars-ok"})
        assert ok.status_code == 200


async def test_the_task_of_an_unknown_queue_or_onboarding_is_not_created(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-task-9")
    async with AsyncSession(bind=db, join_transaction_mode="create_savepoint") as session:
        repo = TaskRepository(session)
        for args in [(uuid.UUID(case), "no_such_queue"), (uuid.uuid4(), "sales_ops")]:
            try:
                await repo.create(args[0], args[1], "x")
            except LookupError:
                continue
            raise AssertionError("it should have refused")


async def test_the_approved_task_of_the_seed_names_the_event_the_workflow_listens_for(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-task-10")
    await evaluate(db, case)
    payload = (
        await rows(
            db,
            "SELECT payload FROM runtime.outbox_action "
            f"WHERE onboarding_case_uid = '{case}' AND action_type = 'create_task'",
        )
    )[0][0]
    assert payload["on_complete"] == {"event": CONTACT_DECIDED}
    assert (
        await post(client, event(CONTACT_DECIDED, {"onboarding_id": case}, status="approved"))
    ).status_code == 202
