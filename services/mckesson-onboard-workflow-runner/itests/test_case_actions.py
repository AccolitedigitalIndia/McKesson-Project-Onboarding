"""MPL-1064 / MPL-1078: the one door for hold, resume, cancel and task answers.

``POST /cases/{case_id}/actions``. People are the test users of ``itests/db/006_staff_users.sql``;
each test runs in a rolled-back savepoint (fixtures of ``itests.helpers``).
"""

from __future__ import annotations

import uuid
from typing import Any
from unittest.mock import AsyncMock

import httpx
import pytest
from mckesson_db.permission_matrix import VIEW_ALL_IN_TENANT
from sqlalchemy.ext.asyncio import AsyncConnection

from app.permissions import CANCEL, HOLD
from itests.helpers import (  # noqa: F401  (fixtures)
    ALL_PERMISSIONS,
    TEST_ACTOR,
    build_client,
    client,
    db,
    evaluate,
    one,
    post,
    rows,
    settle,
)
from itests.test_evaluation import begin
from itests.test_task_visibility import (
    CREDIT_SPECIALIST,
    ONBOARDING_LEAD,
    PEOPLE,
    owning_tenant,
)
from itests.test_tasks import make_task
from itests.test_workflow_v2 import MANDATORY, task_id, v2_start

# What PERM_0002 and ROLE_0005 give the Team Lead: hold and cancel, the task codes and the view of
# every case of its tenants (without that one a lead sees only the cases it owns: 404 on the rest).
LEAD_PERMISSIONS = ALL_PERMISSIONS | {"task.reassign", VIEW_ALL_IN_TENANT, *HOLD, *CANCEL}


async def own_customer(client: httpx.AsyncClient, opportunity: str, **kw: Any) -> str:  # noqa: F811
    """A v2 case with its own customer and contact (the name and contact checks refuse a repeat)."""
    unique = uuid.uuid4().hex[:8]
    email = f"dr.patel.{unique}@example.com"
    body = v2_start(opportunity, **kw)
    body["tenant"]["name"] = f"Patel Ophthalmology {unique}"
    body["contact"]["email"] = email
    body["values"]["primary_contact_email"] = email
    response = await post(client, body)
    assert response.status_code == 202, response.text
    return str(response.json()["onboarding_case_uid"])


def person(
    db: AsyncConnection,  # noqa: F811
    who: str,
    scope: str,
    permissions: frozenset[str] = LEAD_PERMISSIONS,
) -> httpx.AsyncClient:
    return build_client(db, actor=who, scope=scope, permissions=permissions, also_permitted=PEOPLE)


async def act(c: httpx.AsyncClient, case: str, action: str, **body: Any) -> httpx.Response:
    return await c.post(f"/cases/{case}/actions", json={"action": action, **body})


def code(response: httpx.Response) -> str:
    return str(response.json()["error"]["code"])


async def status(db: AsyncConnection, case: str) -> str:  # noqa: F811
    return str(await one(db, f"SELECT status FROM runtime.onboarding_case WHERE uid = '{case}'"))


async def history(db: AsyncConnection, case: str) -> list[tuple[Any, ...]]:  # noqa: F811
    found = await rows(
        db,
        "SELECT h.from_status, h.to_status, r.code_key, h.note "
        "FROM runtime.onboarding_status_history h "
        "LEFT JOIN config.reason_code r ON r.uid = h.reason_code_uid "
        f"WHERE h.onboarding_case_uid = '{case}' AND h.from_status IS NOT NULL",
    )
    # one transaction: the rows share a timestamp, so compare them unordered
    return sorted(tuple("" if v is None else v for v in r) for r in found)


async def started_case(client: httpx.AsyncClient, db: AsyncConnection, opp: str) -> str:  # noqa: F811
    case = await begin(client, opp)
    await evaluate(db, case)
    return case


async def test_hold_then_resume_changes_the_case_status(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await started_case(client, db, "1064-act-1")
    scope = await owning_tenant(db, case)
    async with person(db, ONBOARDING_LEAD, scope) as lead:
        held = await act(lead, case, "hold", reason="awaiting_customer", note="called twice")
        assert held.status_code == 200, held.text
        assert held.json() == {"case_id": case, "action": "hold", "accepted": True}
        await evaluate(db, case)
        assert await status(db, case) == "on_hold"

        # a resume keeps no note: one sent is refused, not lost
        noted = await act(lead, case, "resume", note="back")
        assert noted.status_code == 422 and code(noted) == "note_not_allowed"
        assert await status(db, case) == "on_hold"

        resumed = await act(lead, case, "resume")
        assert resumed.status_code == 200, resumed.text
        await evaluate(db, case)
        assert await status(db, case) == "active"
    assert await history(db, case) == [
        ("active", "on_hold", "awaiting_customer", "called twice"),
        ("on_hold", "active", "", ""),
    ]


async def test_a_hold_resume_and_cancel_each_leave_one_audit_record(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await started_case(client, db, "1064-audit-1")
    scope = await owning_tenant(db, case)
    async with person(db, ONBOARDING_LEAD, scope) as lead:
        assert (await act(lead, case, "hold", reason="awaiting_customer")).status_code == 200
        await evaluate(db, case)
        assert (await act(lead, case, "resume")).status_code == 200
        await evaluate(db, case)
        # refused: nothing changes, nothing is recorded
        assert (await act(lead, case, "resume")).status_code == 409
        cancelled = await act(lead, case, "cancel", reason="not_eligible", note="no reply")
        assert cancelled.status_code == 200, cancelled.text
        await evaluate(db, case)
    found = await rows(
        db,
        "SELECT action, old_values->>'status', new_values->>'status', actor_uid IS NOT NULL "
        "FROM audit.audit_log "
        f"WHERE entity_type = 'case' AND entity_uid = '{case}'",
    )
    # one transaction: the records share a timestamp, so compare them unordered
    assert sorted(tuple(r) for r in found) == sorted(
        [
            ("status_change", "active", "on_hold", True),
            ("status_change", "on_hold", "active", True),
            ("status_change", "active", "cancelled", True),
        ]
    )


async def test_cancel_ends_the_case_with_its_reason_and_note(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await started_case(client, db, "1064-act-2")
    scope = await owning_tenant(db, case)
    async with person(db, ONBOARDING_LEAD, scope) as lead:
        cancelled = await act(lead, case, "cancel", reason="not_eligible", note="out of area")
        assert cancelled.status_code == 200, cancelled.text
        await evaluate(db, case)
        assert await status(db, case) == "cancelled"
        again = await act(lead, case, "cancel", reason="not_eligible")
        assert again.status_code == 409 and code(again) == "case_closed"
        resumed = await act(lead, case, "resume")
        assert resumed.status_code == 409 and code(resumed) == "case_not_on_hold"
    assert await history(db, case) == [("active", "cancelled", "not_eligible", "out of area")]


async def _tasks(db: AsyncConnection, case: str) -> dict[str, str]:  # noqa: F811
    found = await rows(
        db, f"SELECT uid::text, status FROM runtime.task WHERE onboarding_case_uid = '{case}'"
    )
    return {str(r[0]): str(r[1]) for r in found}


async def test_a_cancel_cancels_the_open_tasks_and_deletes_nothing(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    """MPL-1064 AC7: once the controller applies the cancel, every open task of the case is
    ``cancelled`` and no task row is deleted. A task is not answered once the cancel is accepted,
    even before it is applied (409 ``case_closed``)."""
    case = await started_case(client, db, "1064-act-9")
    scope = await owning_tenant(db, case)
    first = await make_task(db, case, event_type=None)
    second = await make_task(db, case, event_type=None)
    before = await _tasks(db, case)
    assert before[first] == before[second] == "open"
    async with person(db, ONBOARDING_LEAD, scope) as lead:
        cancelled = await act(lead, case, "cancel", reason="not_eligible")
        assert cancelled.status_code == 200, cancelled.text
        pending = await act(lead, case, "answer_task", task_id=first)
        assert pending.status_code == 409 and code(pending) == "case_closed"
        await evaluate(db, case)
        assert await status(db, case) == "cancelled"
        applied = await act(lead, case, "answer_task", task_id=second)
        assert applied.status_code == 409 and code(applied) == "case_closed"
    after = await _tasks(db, case)
    assert after.keys() == before.keys(), "no task row was deleted"
    for uid, was in before.items():
        if was in ("open", "in_progress"):
            assert after[uid] == "cancelled", uid
        else:
            assert after[uid] == was, uid
    assert (
        await one(
            db,
            "SELECT count(*) FROM runtime.task "
            f"WHERE onboarding_case_uid = '{case}' AND status = 'cancelled' "
            "AND cancelled_at IS NULL",
        )
        == 0
    ), "a cancelled task carries when it was cancelled"


async def test_a_second_hold_is_refused(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    """Review Focus 1: a double click. The second hold is refused before the controller has applied
    the first (the request is pending) and after it, and only one history row is written."""
    case = await started_case(client, db, "1064-act-3")
    scope = await owning_tenant(db, case)
    async with person(db, ONBOARDING_LEAD, scope) as lead:
        first = await act(lead, case, "hold", reason="awaiting_customer")
        assert first.status_code == 200, first.text
        pending = await act(lead, case, "hold", reason="awaiting_customer")
        assert pending.status_code == 409 and code(pending) == "case_not_active"
        await evaluate(db, case)
        applied = await act(lead, case, "hold", reason="awaiting_customer")
        assert applied.status_code == 409 and code(applied) == "case_not_active"
        await evaluate(db, case)
    assert await status(db, case) == "on_hold"
    assert len(await history(db, case)) == 1
    assert (
        await one(
            db,
            "SELECT count(*) FROM runtime.event_inbox "
            f"WHERE onboarding_case_uid = '{case}' "
            "AND event_type = 'command_center.onboarding.held'",
        )
        == 1
    ), "a refused hold stores no event"


async def test_a_person_without_the_code_is_refused(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    """Review Focus 2: a person who may approve tasks (ACT) but holds neither case.hold nor
    case.cancel."""
    case = await started_case(client, db, "1064-act-4")
    scope = await owning_tenant(db, case)
    task = await make_task(db, case, event_type=None)
    perms = (ALL_PERMISSIONS | {VIEW_ALL_IN_TENANT}) - {*HOLD, *CANCEL}
    async with person(db, ONBOARDING_LEAD, scope, perms) as approver:
        assert (await act(approver, case, "hold", reason="awaiting_customer")).status_code == 403
        assert (await act(approver, case, "resume")).status_code == 403
        assert (await act(approver, case, "cancel", reason="not_eligible")).status_code == 403
        answered = await act(approver, case, "answer_task", task_id=task, note="done")
        assert answered.status_code == 200, answered.text
    assert await status(db, case) == "active"
    assert await history(db, case) == []
    # a holder of case.hold only may not answer a task, nor cancel
    async with person(db, ONBOARDING_LEAD, scope, frozenset({*HOLD, VIEW_ALL_IN_TENANT})) as holder:
        other = await make_task(db, case, event_type=None)
        assert (await act(holder, case, "answer_task", task_id=other)).status_code == 403
        assert (await act(holder, case, "cancel", reason="not_eligible")).status_code == 403


async def test_a_case_of_another_tenant_is_not_found(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await started_case(client, db, "1064-act-5")
    async with person(db, ONBOARDING_LEAD, str(uuid.uuid4())) as stranger:
        held = await act(stranger, case, "hold", reason="awaiting_customer")
        assert held.status_code == 404 and code(held) == "case_not_found"
        missing = await act(stranger, str(uuid.uuid4()), "hold", reason="awaiting_customer")
        assert missing.status_code == 404 and code(missing) == "case_not_found"
    assert await status(db, case) == "active"


async def test_a_case_the_viewer_may_not_open_is_not_found(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    """A credit specialist with the codes but no credit task on the case may not open it."""
    case = await started_case(client, db, "1064-act-6")
    scope = await owning_tenant(db, case)
    async with person(
        db, CREDIT_SPECIALIST, scope, LEAD_PERMISSIONS - {VIEW_ALL_IN_TENANT}
    ) as specialist:
        held = await act(specialist, case, "hold", reason="awaiting_customer")
        assert held.status_code == 404 and code(held) == "case_not_found"
        cancelled = await act(specialist, case, "cancel", reason="not_eligible")
        assert cancelled.status_code == 404
    assert await history(db, case) == []


async def test_hold_and_cancel_need_a_known_reason(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await started_case(client, db, "1064-act-7")
    scope = await owning_tenant(db, case)
    async with person(db, ONBOARDING_LEAD, scope) as lead:
        for action in ("hold", "cancel"):
            none = await act(lead, case, action)
            assert none.status_code == 422 and code(none) == "reason_required"
            bogus = await act(lead, case, action, reason="bogus")
            assert bogus.status_code == 422 and code(bogus) == "unknown_reason"
        # a reason of the other scope is not a hold reason
        wrong = await act(lead, case, "hold", reason="not_eligible")
        assert wrong.status_code == 422 and code(wrong) == "unknown_reason"
    await evaluate(db, case)
    assert await status(db, case) == "active"
    assert await history(db, case) == []


async def _task_row(db: AsyncConnection, task: str) -> tuple[Any, ...]:  # noqa: F811
    return (
        await rows(
            db,
            "SELECT status, outcome, completed_by, completion_note FROM runtime.task "
            f"WHERE uid = '{task}'",
        )
    )[0]


async def _answer_events(db: AsyncConnection, case: str) -> list[str]:  # noqa: F811
    found = await rows(
        db,
        "SELECT event_type FROM runtime.event_inbox "
        f"WHERE onboarding_case_uid = '{case}' AND dedupe_key LIKE 'task:%'",
    )
    return sorted(str(r[0]) for r in found)


async def test_answer_task_is_the_same_as_approve(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    """The Sales review of a case with a mandatory field missing, answered ``override`` with a
    note: once through ``/tasks/{id}/approve``, once through the case action door."""
    by_approve = await own_customer(client, "1078-answer-1", without=("specialty",))
    by_action = await own_customer(client, "1078-answer-2", without=("specialty",))
    await settle(db, by_approve)
    await settle(db, by_action)
    approve_task = await task_id(db, by_approve, MANDATORY)
    action_task = await task_id(db, by_action, MANDATORY)
    note = "the customer has none"

    approved = await client.post(
        f"/tasks/{approve_task}/approve",
        json={"actor": "a.shah", "answer": "override", "note": note},
    )
    assert approved.status_code == 200, approved.text
    answered = await act(
        client, by_action, "answer_task", task_id=action_task, answer="override", note=note
    )
    assert answered.status_code == 200, answered.text
    assert answered.json() == {"case_id": by_action, "action": "answer_task", "accepted": True}

    assert await _task_row(db, action_task) == await _task_row(db, approve_task)
    assert (await _task_row(db, action_task))[:3] == ("done", "override", TEST_ACTOR)
    assert await _answer_events(db, by_action) == await _answer_events(db, by_approve)

    # a task of another case is refused, and so is an answer with no task
    other = await act(client, by_action, "answer_task", task_id=approve_task, answer="override")
    assert other.status_code == 422 and code(other) == "task_not_of_case"
    no_task = await act(client, by_action, "answer_task", answer="override")
    assert no_task.status_code == 422 and code(no_task) == "task_required"


async def test_the_case_is_woken_after_an_action(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    woken = AsyncMock(return_value=True)
    monkeypatch.setattr("app.routes.case_actions.wake_after_commit", woken)
    case = await started_case(client, db, "1064-act-8")
    scope = await owning_tenant(db, case)
    task = await make_task(db, case, event_type=None)
    async with person(db, ONBOARDING_LEAD, scope) as lead:
        assert (await act(lead, case, "hold", reason="awaiting_customer")).status_code == 200
        assert woken.await_count == 1
        # refused: nothing is woken
        assert (await act(lead, case, "hold", reason="awaiting_customer")).status_code == 409
        assert woken.await_count == 1
        await evaluate(db, case)
        assert (await act(lead, case, "resume")).status_code == 200
        assert (await act(lead, case, "answer_task", task_id=task)).status_code == 200
    assert woken.await_count == 3
    assert all(call.args[1] == uuid.UUID(case) for call in woken.await_args_list)
