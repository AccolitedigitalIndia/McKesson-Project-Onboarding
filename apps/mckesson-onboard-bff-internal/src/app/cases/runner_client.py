"""The workflow runner's task API, for the database case source.

A case's tasks live in the workflow runner (`GET /tasks`, `POST /tasks/{id}/approve`). The runner
decides who may see and answer a task from the person's roles and tenants, so every call here is
made for a person: their uid in `X-Actor-Uid` (the runner reads their permissions again) and their
tenants in `X-Tenant-Scope`, with this service's own key in `X-Service-Token`. Nothing the browser
sends is forwarded. Never logged: bodies, notes, values, names (ids, route, status, duration).
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Mapping
from datetime import datetime
from typing import Any

import httpx
from app.cases.acting import Acting
from app.cases.records import TaskAnswerDef, TaskRecord
from app.cases.source import CaseActionRefusedError, CaseNotFoundError
from app.routes.workflow import ACTOR_HEADER, SCOPE_HEADER, worker_token, worker_url
from fastapi import HTTPException
from mckesson_logging import Category, Outcome, get_logger

log = get_logger(__name__)

TIMEOUT_SECONDS = 15.0
# `GET /cases/visible` pages (the runner's maximum page is 1000); 50 pages is a safety stop of
# 50,000 cases, far above any tenant, so a runner that never ends a page cannot loop us forever.
VISIBLE_PAGE_SIZE = 1000
VISIBLE_MAX_PAGES = 50
# `GET /tasks` pages (the runner's maximum page is 500); 40 pages is a safety stop of 20,000 open
# tasks.
TASK_PAGE_SIZE = 500
TASK_MAX_PAGES = 40


def _unavailable(status: int, text: str) -> HTTPException:
    """The runner is not configured or not reachable: 503/502, never an allow."""
    return HTTPException(status_code=status, detail=text)


def _ms(started: float) -> float:
    return round((time.perf_counter() - started) * 1000, 2)


def _error_code(response: httpx.Response) -> str:
    try:
        code = response.json()["error"]["code"]
    except (ValueError, KeyError, TypeError):
        return "refused"
    return code if isinstance(code, str) and code else "refused"


def to_task_record(raw: Mapping[str, Any]) -> TaskRecord:
    """One runner `TaskOut` as the BFF's `TaskRecord` (what the case pages and rules read)."""
    answers = tuple(
        TaskAnswerDef(
            status=str(a["status"]),
            label=str(a.get("label") or a["status"]),
            event=a.get("event"),
            requires_note=bool(a.get("requires_note")),
            ask_values=tuple(str(v) for v in a.get("ask_values") or ()),
            ask_owner=bool(a.get("ask_owner")),
            owner_role=a.get("owner_role"),
        )
        for a in raw.get("answer_options") or ()
    )
    step = str(raw.get("step") or "")
    return TaskRecord(
        id=str(raw["task_id"]),
        case_id=str(raw["onboarding_id"]),
        title=str(raw["title"]),
        role=str(raw.get("role") or ""),
        user_type=str(raw.get("user_type") or "internal"),
        status=str(raw["status"]),
        created_at=datetime.fromisoformat(str(raw["created_at"])),
        step=step,
        key=step,
        answers=answers,
        open_question=raw.get("open_question"),
        note=None,
        outcome=raw.get("outcome"),
        completed_by=raw.get("completed_by"),
        completed_at=(
            datetime.fromisoformat(str(raw["completed_at"])) if raw.get("completed_at") else None
        ),
    )


class RunnerTasks:
    def __init__(self, client: httpx.AsyncClient | None = None) -> None:
        self._client = client

    def _headers(self, who: Acting) -> dict[str, str]:
        token = worker_token()
        if worker_url() is None or token is None:
            log.error("upstream_not_configured", target="workflow_runner", route="case_tasks")
            raise _unavailable(503, "The workflow service is not configured")
        return {
            "x-service-token": token,
            ACTOR_HEADER: str(who.user_uid),
            SCOPE_HEADER: ",".join(sorted(str(t) for t in who.tenant_uids)),
        }

    async def _send(
        self,
        who: Acting,
        method: str,
        path: str,
        *,
        route: str,
        params: Mapping[str, str] | None = None,
        json: Mapping[str, Any] | None = None,
    ) -> httpx.Response:
        headers = self._headers(who)
        started = time.perf_counter()
        try:
            if self._client is not None:
                response = await self._client.request(
                    method, f"{worker_url()}{path}", params=params, json=json, headers=headers
                )
            else:
                async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
                    response = await client.request(
                        method, f"{worker_url()}{path}", params=params, json=json, headers=headers
                    )
        except httpx.HTTPError as exc:
            log.error(
                "upstream_call_failed",
                target="workflow_runner",
                route=route,
                method=method,
                error_type=type(exc).__name__,
                duration_ms=_ms(started),
            )
            raise _unavailable(502, "The workflow service is not reachable") from None
        log.info(
            "upstream_called",
            target="workflow_runner",
            route=route,
            method=method,
            status=response.status_code,
            duration_ms=_ms(started),
        )
        if response.status_code >= 500:
            raise _unavailable(503, "The workflow service is unavailable")
        return response

    @staticmethod
    def _no_tasks(route: str, response: httpx.Response) -> list[TaskRecord]:
        """A read the runner refuses (no permission there, a scope it does not know) shows no
        tasks: the queue and the case page still open. Only an answer is refused out loud."""
        log.warning(
            "upstream_read_refused",
            target="workflow_runner",
            route=route,
            status=response.status_code,
        )
        return []

    @staticmethod
    def _degraded(route: str) -> list[TaskRecord]:
        """The runner is down or not reachable (`_send` logged it): a read shows no tasks, so the
        dashboard and the case page still open on what the database holds. An answer never
        degrades: a release that cannot be delivered is refused."""
        log.warning("upstream_read_degraded", target="workflow_runner", route=route)
        return []

    async def open_tasks(self, who: Acting) -> list[TaskRecord]:
        """Every open task the person may see (the runner applies their roles and tenants), read
        page by page until a short page. A page that fails or is refused shows no tasks, never a
        part of the list."""
        tasks: list[TaskRecord] = []
        for page in range(TASK_MAX_PAGES):
            try:
                response = await self._send(
                    who,
                    "GET",
                    "/tasks",
                    route="tasks.list",
                    params={
                        "status": "open",
                        "limit": str(TASK_PAGE_SIZE),
                        "offset": str(page * TASK_PAGE_SIZE),
                    },
                )
            except HTTPException:
                return self._degraded("tasks.list")
            if response.status_code != 200:
                return self._no_tasks("tasks.list", response)
            rows = response.json()
            tasks.extend(to_task_record(t) for t in rows)
            if len(rows) < TASK_PAGE_SIZE:
                return tasks
        log.warning(
            "open_tasks_truncated",
            target="workflow_runner",
            route="tasks.list",
            tasks=len(tasks),
            category=Category.INTEGRATION,
            outcome=Outcome.FAILURE,
        )
        return tasks

    async def visible_cases(
        self, who: Acting, case_id: str | None = None
    ) -> dict[str, tuple[str, ...]]:
        """The cases the person may see, with why (`full_view`, `owner`, `open_task`,
        `task_history`): the runner's rule (`GET /cases/visible`), the one the task list and the
        case page use, read page by page until the runner has no more (no case is cut off). A
        runner that is down or not configured is an error (503/502); so is an answer that is not
        a 200 or the person's own refusal (a 404 from an older runner, a 401 for a wrong or rotated
        service key, a 4xx it did not mean): an empty queue must never stand for "the runner
        failed". Only a 403 (the person may not read cases there) is no cases. This decides who
        sees a case, so it never falls back to "every case". With `case_id` only that case is asked
        about (one row at most; an id that is not a uuid is no case)."""
        if case_id is not None:
            try:
                uuid.UUID(case_id)
            except ValueError:
                return {}
        visible: dict[str, tuple[str, ...]] = {}
        for page in range(VISIBLE_MAX_PAGES):
            response = await self._send(
                who,
                "GET",
                "/cases/visible",
                route="cases.visible",
                params={
                    "limit": str(VISIBLE_PAGE_SIZE),
                    "offset": str(page * VISIBLE_PAGE_SIZE),
                    **({"case_id": case_id} if case_id else {}),
                },
            )
            if response.status_code == 403:
                log.warning(
                    "upstream_read_refused",
                    target="workflow_runner",
                    route="cases.visible",
                    status=response.status_code,
                )
                return {}
            if response.status_code != 200:
                log.error(
                    "upstream_answer_unexpected",
                    target="workflow_runner",
                    route="cases.visible",
                    status=response.status_code,
                )
                raise _unavailable(502, "The workflow service gave an unexpected answer")
            rows = response.json()
            for row in rows:
                visible[str(row["case_id"])] = tuple(str(r) for r in row.get("reasons") or ())
            if len(rows) < VISIBLE_PAGE_SIZE:
                return visible
        log.warning(
            "visible_cases_truncated",
            target="workflow_runner",
            route="cases.visible",
            cases=len(visible),
        )
        return visible

    async def tasks_of(self, who: Acting, case_id: str, *, status: str | None) -> list[TaskRecord]:
        """The tasks of one case, open (the default) or one status, oldest first."""
        params = {"onboarding_id": case_id}
        if status:
            params["status"] = status
        try:
            response = await self._send(who, "GET", "/tasks", route="tasks.list", params=params)
        except HTTPException:
            return self._degraded("tasks.list")
        if response.status_code != 200:
            return self._no_tasks("tasks.list", response)
        return sorted((to_task_record(t) for t in response.json()), key=lambda t: t.created_at)

    async def answer(
        self,
        who: Acting,
        task_id: str,
        *,
        answer: str | None,
        note: str | None = None,
        values: Mapping[str, str] | None = None,
        owner_id: str | None = None,
    ) -> TaskRecord:
        """Answer a task as the person. The runner checks what the answer asks for and refuses with
        a stable code (`note_required`, `owner_required`, `task_not_open` ...)."""
        try:
            uuid.UUID(task_id)
        except ValueError:
            raise CaseNotFoundError(task_id) from None
        body: dict[str, Any] = {"actor": str(who.user_uid)}
        if answer is not None:
            body["answer"] = answer
        if note:
            body["note"] = note
        if values:
            body["values"] = dict(values)
        if owner_id:
            body["owner_user_uid"] = owner_id
        response = await self._send(
            who, "POST", f"/tasks/{task_id}/approve", route="tasks.approve", json=body
        )
        if response.status_code == 404:
            raise CaseNotFoundError(task_id)
        if response.status_code != 200:
            raise CaseActionRefusedError(_error_code(response))
        return to_task_record(response.json()["task"])
