"""The runner's task API as the database case source uses it (no network: `httpx.MockTransport`)."""

from __future__ import annotations

import json
import uuid

import httpx
import pytest
from app.cases import runner_client
from app.cases.acting import Acting
from app.cases.runner_client import RunnerTasks, to_task_record
from app.cases.source import CaseActionRefusedError, CaseNotFoundError
from fastapi import HTTPException
from structlog.testing import capture_logs

USER = uuid.UUID("00000000-0000-0000-0000-0000000000a1")
TENANT = uuid.UUID("00000000-0000-0000-0000-0000000000b2")
TASK = "00000000-0000-0000-0000-0000000000c3"
CASE = "00000000-0000-0000-0000-0000000000d4"
WHO = Acting(USER, frozenset({TENANT}))

RAW_TASK = {
    "task_id": TASK,
    "onboarding_id": CASE,
    "step": "S01",
    "role": "bd.sales_ae",
    "user_type": "internal",
    "title": "Sales review",
    "status": "open",
    "open_question": None,
    "outcome": None,
    "completed_by": None,
    "completed_at": None,
    "created_at": "2026-12-21T10:00:00+00:00",
    "answer_options": [
        {"status": "release", "label": "Release", "event": "command_center.case.released"},
        {"status": "cancel", "label": "Cancel", "requires_note": True},
    ],
}


@pytest.fixture(autouse=True)
def _runner_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WORKFLOW_RUNNER_URL", "http://runner.test")
    monkeypatch.setenv("WORKFLOW_RUNNER_TOKEN", "a-service-key-0123456789")


def _client(handler: httpx.MockTransport) -> RunnerTasks:
    return RunnerTasks(httpx.AsyncClient(transport=handler))


def test_a_runner_task_becomes_a_task_record() -> None:
    task = to_task_record(RAW_TASK)
    assert (task.id, task.case_id, task.role, task.step, task.status) == (
        TASK,
        CASE,
        "bd.sales_ae",
        "S01",
        "open",
    )
    release, cancel = task.answers
    assert release.event == "command_center.case.released"
    assert cancel.requires_note is True and cancel.event is None


@pytest.mark.asyncio
async def test_tasks_are_asked_for_as_the_person_with_their_tenants() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=[RAW_TASK])

    tasks = await _client(httpx.MockTransport(handler)).tasks_of(WHO, CASE, status="open")

    assert [t.id for t in tasks] == [TASK]
    request = seen[0]
    assert request.url.path == "/tasks"
    assert dict(request.url.params) == {"onboarding_id": CASE, "status": "open"}
    assert request.headers["x-actor-uid"] == str(USER)
    assert request.headers["x-tenant-scope"] == str(TENANT)
    assert request.headers["x-service-token"] == "a-service-key-0123456789"


@pytest.mark.asyncio
async def test_an_answer_is_posted_with_the_person_as_actor() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"task": {**RAW_TASK, "status": "done"}, "event": None})

    done = await _client(httpx.MockTransport(handler)).answer(
        WHO, TASK, answer="cancel", note="why", owner_id=None
    )

    assert done.status == "done"
    assert seen[0].url.path == f"/tasks/{TASK}/approve"
    assert json.loads(seen[0].content) == {"actor": str(USER), "answer": "cancel", "note": "why"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "code", "reason"),
    [(409, "task_not_open", "task_not_open"), (422, "note_required", "note_required")],
)
async def test_a_refusal_keeps_the_runners_code(status: int, code: str, reason: str) -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"error": {"code": code, "message": "x"}})

    with pytest.raises(CaseActionRefusedError) as raised:
        await _client(httpx.MockTransport(handler)).answer(WHO, TASK, answer="cancel")
    assert raised.value.reason == reason


@pytest.mark.asyncio
async def test_a_task_the_runner_does_not_show_is_not_found() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": {"code": "task_not_found", "message": "x"}})

    with pytest.raises(CaseNotFoundError):
        await _client(httpx.MockTransport(handler)).answer(WHO, TASK, answer="release")


@pytest.mark.asyncio
async def test_a_task_id_that_is_not_a_uuid_never_reaches_the_runner() -> None:
    def handler(_: httpx.Request) -> httpx.Response:  # pragma: no cover - must not be called
        raise AssertionError("the runner was called")

    with pytest.raises(CaseNotFoundError):
        await _client(httpx.MockTransport(handler)).answer(WHO, "../x", answer="release")


@pytest.mark.asyncio
async def test_an_upstream_failure_is_a_503_never_an_allow() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="boom: internal text")

    with pytest.raises(HTTPException) as raised:
        await _client(httpx.MockTransport(handler)).answer(WHO, TASK, answer="release")
    assert raised.value.status_code == 503
    assert "boom" not in str(raised.value.detail)


@pytest.mark.asyncio
async def test_visible_cases_are_read_page_by_page_until_the_runner_has_no_more() -> None:
    seen: list[dict[str, str]] = []
    total = 1500

    def handler(request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        seen.append(params)
        start, size = int(params["offset"]), int(params["limit"])
        rows = [
            {"case_id": str(uuid.UUID(int=i)), "reasons": ["full_view"]}
            for i in range(start, min(start + size, total))
        ]
        return httpx.Response(200, json=rows)

    visible = await _client(httpx.MockTransport(handler)).visible_cases(WHO)

    assert len(visible) == total
    assert [(p["limit"], p["offset"]) for p in seen] == [("1000", "0"), ("1000", "1000")]


@pytest.mark.asyncio
async def test_one_case_is_asked_about_with_its_id_and_one_request() -> None:
    seen: list[dict[str, str]] = []
    case = str(uuid.uuid4())

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(dict(request.url.params))
        return httpx.Response(200, json=[{"case_id": case, "reasons": ["owner"]}])

    visible = await _client(httpx.MockTransport(handler)).visible_cases(WHO, case)

    assert visible == {case: ("owner",)}
    assert [p["case_id"] for p in seen] == [case]


@pytest.mark.asyncio
async def test_an_id_that_is_not_a_uuid_is_no_case_and_no_request() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        raise AssertionError("the runner must not be asked")

    assert await _client(httpx.MockTransport(handler)).visible_cases(WHO, "not-a-uuid") == {}


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 404, 400, 422])
async def test_an_unexpected_visible_cases_answer_is_a_502_not_an_empty_queue(status: int) -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"detail": "x"})

    with pytest.raises(HTTPException) as raised:
        await _client(httpx.MockTransport(handler)).visible_cases(WHO)
    assert raised.value.status_code == 502


@pytest.mark.asyncio
async def test_a_server_error_on_visible_cases_is_a_503() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="boom")

    with pytest.raises(HTTPException) as raised:
        await _client(httpx.MockTransport(handler)).visible_cases(WHO)
    assert raised.value.status_code == 503


@pytest.mark.asyncio
async def test_a_runner_that_refuses_the_person_shows_no_cases() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"detail": "no"})

    assert await _client(httpx.MockTransport(handler)).visible_cases(WHO) == {}


@pytest.mark.asyncio
async def test_an_unreachable_runner_is_a_502() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    with pytest.raises(HTTPException) as raised:
        await _client(httpx.MockTransport(handler)).answer(WHO, TASK, answer="release")
    assert raised.value.status_code == 502


@pytest.mark.asyncio
async def test_a_runner_that_is_not_configured_is_a_503(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("WORKFLOW_RUNNER_URL")
    with pytest.raises(HTTPException) as raised:
        await RunnerTasks().answer(WHO, TASK, answer="release")
    assert raised.value.status_code == 503


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [403, 404, 422])
async def test_a_read_the_runner_refuses_shows_no_tasks_instead_of_failing(status: int) -> None:
    """The queue and the case page ask on every load: a refused read is "no tasks"."""
    client = _client(httpx.MockTransport(lambda r: httpx.Response(status, json={"detail": "x"})))
    assert await client.open_tasks(WHO) == []
    assert await client.tasks_of(WHO, CASE, status="open") == []


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [502, 503])
async def test_a_runner_outage_degrades_reads_but_never_an_answer(status: int) -> None:
    client = _client(httpx.MockTransport(lambda r: httpx.Response(status, json={})))
    assert await client.open_tasks(WHO) == []
    assert await client.tasks_of(WHO, CASE, status="done") == []
    with pytest.raises(HTTPException) as down:
        await client.answer(WHO, TASK, answer="release")
    assert down.value.status_code == 503


def _paged_tasks(total: int, seen: list[dict[str, str]]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        params = dict(request.url.params)
        seen.append(params)
        start = int(params.get("offset", "0"))
        end = min(start + int(params.get("limit", "100")), total)
        rows = [{**RAW_TASK, "task_id": str(uuid.UUID(int=i))} for i in range(start, end)]
        return httpx.Response(200, json=rows)

    return httpx.MockTransport(handler)


@pytest.mark.asyncio
@pytest.mark.parametrize(("total", "requests"), [(0, 1), (101, 1), (500, 2), (1100, 3)])
async def test_open_tasks_are_read_until_a_short_page(total: int, requests: int) -> None:
    seen: list[dict[str, str]] = []

    tasks = await _client(_paged_tasks(total, seen)).open_tasks(WHO)

    assert len({t.id for t in tasks}) == len(tasks) == total
    assert [(p["status"], p["limit"], p["offset"]) for p in seen] == [
        ("open", "500", str(500 * page)) for page in range(requests)
    ]


@pytest.mark.asyncio
async def test_open_tasks_stop_at_the_page_bound_with_a_warning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(runner_client, "TASK_PAGE_SIZE", 2)
    monkeypatch.setattr(runner_client, "TASK_MAX_PAGES", 3)
    seen: list[dict[str, str]] = []

    with capture_logs() as logs:
        tasks = await _client(_paged_tasks(10, seen)).open_tasks(WHO)

    assert len(tasks) == 6
    assert len(seen) == 3
    [line] = [e for e in logs if e["event"] == "open_tasks_truncated"]
    assert line["log_level"] == "warning"


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [403, 500])
async def test_a_later_page_that_fails_shows_no_tasks(
    monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    monkeypatch.setattr(runner_client, "TASK_PAGE_SIZE", 1)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params["offset"] == "0":
            return httpx.Response(200, json=[RAW_TASK])
        return httpx.Response(status, json={})

    assert await _client(httpx.MockTransport(handler)).open_tasks(WHO) == []
