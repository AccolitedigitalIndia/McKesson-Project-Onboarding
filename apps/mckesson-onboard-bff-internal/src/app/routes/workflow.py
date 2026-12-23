"""The workflow runner for staff: a gated pass-through to the internal workflow-runner.

The staff app reads and works the onboarding tasks here and (for the configurator role) edits the
workflow definition. The worker has no sign-in of its own, so this is where the person is checked:

* **Who may call**: each route declares the permissions it needs (read from the database on every
  call by the interceptor, ADR-0007). The pairings are proposed, pending product confirmation.
* **Which cases**: tasks and outbox actions belong to a case, and a case belongs to an internal
  tenant (ADR-0008). The worker filters by ``X-Tenant-Scope``; this service sets it from the
  person's tenants, read from the database for this request. A header sent by the browser is never
  forwarded, and a person with no tenants sees nothing.
* **Who acted**: the signed-in person's uid goes to the worker as ``X-Actor-Uid`` (the worker checks
  their permissions again from the database and records them as the actor; whatever the browser
  sent is replaced). ``actor`` on an approval is set to the same uid.
* Only the routes below are reachable: the configurator pass-through checks every path segment,
  and the worker's mock document upload and its dev test page are not exposed.
* The workflow definition (``/configurator/**``) is not the worker's: it is served by the
  configurator-service (``mckesson-onboard-configurator-service``), which owns the ``config``
  schema and asks the user-service for ``configurator.access`` again on every call.

``WORKFLOW_RUNNER_URL`` is the worker's base URL (for example ``http://workflow-runner:8004``).
``WORKFLOW_RUNNER_TOKEN`` is this service's own key to the worker (the ``bff-internal`` entry of the
worker's ``WORKFLOW_RUNNER_TOKENS``), sent as ``X-Service-Token``.
``CONFIGURATOR_SERVICE_URL`` is the configurator-service's base URL (for example
``http://configurator-service:8010``) and ``CONFIGURATOR_SERVICE_TOKEN`` this service's own key to
it (the ``bff-internal`` entry of its ``CONFIGURATOR_SERVICE_TOKENS``).
Nothing here logs a body: only ids, the route name, the status and the duration.
"""

from __future__ import annotations

import json
import os
import re
import time
import uuid
from collections.abc import AsyncIterator
from typing import Annotated, Any

import httpx
from app.deps import Staff
from authz_core import requires, requires_any
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from mckesson_logging import REQUEST_ID_HEADER, correlation_headers, error_envelope, get_logger

log = get_logger(__name__)

SCOPE_HEADER = "X-Tenant-Scope"
ACTOR_HEADER = "X-Actor-Uid"
CONFIGURATOR_PERMISSION = "configurator.access"
CASE_VIEW_PERMISSION = "roles.manage"  # the administrator
# Who may read the task queues, and who may act on a task or an action (pending confirmation).
VIEW_PERMISSIONS = ("queue.view_own", "queue.view_team", "case.view_cross_team")
ACT_PERMISSIONS = (
    "document.review",
    "signoff.business_unit",
    "task.reassign",
    "validation.override",
)
RETRY_PERMISSIONS = ("task.reassign", "validation.override")
# Hold and resume need ``case.hold``, cancel ``case.cancel``, a task answer one of ACT; the worker
# checks the code of the submitted action, this gate only lets in someone who may do any of them.
CASE_ACTION_PERMISSIONS = (*ACT_PERMISSIONS, "case.hold", "case.cancel")

_SEGMENT = re.compile(r"[A-Za-z0-9_-]+")
_TASK_QUERY = {"onboarding_id", "status"}
# ETag and Cache-Control let a caller revalidate (the configurator-service answers them); the
# rest of the upstream headers stay behind. No console route sends or gets them today (only the
# catalog routes the runner reads do): this is kept so a future console route can revalidate.
_FORWARDED_RESPONSE_HEADERS = ("content-type", "etag", "cache-control")
# An upstream that is down or overloaded: the answer keeps its status and says so (the code
# `upstream_unavailable`) and passes Retry-After on.
_UNAVAILABLE_STATUSES = frozenset({502, 503, 504})
UPSTREAM_UNAVAILABLE = "upstream_unavailable"
_ERROR_CODE = re.compile(r"[a-z0-9_.-]{1,64}")

router = APIRouter(prefix="/workflow", tags=["workflow"])


def worker_url() -> str | None:
    return (os.getenv("WORKFLOW_RUNNER_URL") or "").strip().rstrip("/") or None


def worker_token() -> str | None:
    return (os.getenv("WORKFLOW_RUNNER_TOKEN") or "").strip() or None


def configurator_url() -> str | None:
    return (os.getenv("CONFIGURATOR_SERVICE_URL") or "").strip().rstrip("/") or None


def configurator_token() -> str | None:
    return (os.getenv("CONFIGURATOR_SERVICE_TOKEN") or "").strip() or None


async def get_worker_client() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(timeout=15.0) as client:
        yield client


Client = Annotated[httpx.AsyncClient, Depends(get_worker_client)]


def _upstream_error_code(upstream: httpx.Response) -> str | None:
    """The ``error.code`` of an upstream JSON error answer: the code only, never its message."""
    try:
        code = upstream.json()["error"]["code"]
    except (ValueError, KeyError, TypeError):
        return None
    return code if isinstance(code, str) and _ERROR_CODE.fullmatch(code) else None


async def _call(
    client: httpx.AsyncClient,
    staff: Staff,
    method: str,
    path: str,
    *,
    route: str,
    params: dict[str, str] | list[tuple[str, str]] | None = None,
    content: bytes | None = None,
    content_type: str | None = None,
    if_none_match: str | None = None,
    configurator: bool = False,
) -> Response:
    """Call the worker, or (``configurator=True``) the configurator-service, for this person.

    ``params`` may repeat a name (a list of pairs). An upstream 5xx never reaches the browser with
    its own text: the answer keeps the status and carries the standard error envelope and the
    reference of this request."""
    if configurator:
        base, token = configurator_url(), configurator_token()
        target = "configurator_service"
    else:
        base, token = worker_url(), worker_token()
        target = "workflow_runner"
    if base is None or token is None:
        log.error(
            "upstream_not_configured",
            target=target,
            url_set=base is not None,
            token_set=token is not None,
        )
        raise HTTPException(status_code=503, detail="The workflow service is not configured")
    if not getattr(staff, "user_uid", None):
        # Never call a service without saying who acts: the callee would run as the system user (or
        # refuse). A signed-in staff member always has a user id: this is a bug, not a user error,
        # so it is not caught here: the middleware logs it and answers the standard 500 envelope.
        log.error("upstream_actor_missing", target=target, route=route)
        raise RuntimeError("The acting person could not be determined")
    headers = {
        "x-service-token": token,
        # Who is acting: the callee reads this person's permissions from the database and records
        # them as the actor. It believes it only because the call carries this service's key.
        ACTOR_HEADER: str(staff.user_uid),
    }
    if not configurator:
        # Which cases: the worker filters by the person's tenants (the definition is shared).
        headers[SCOPE_HEADER] = ",".join(sorted(str(uid) for uid in staff.tenant_uids))
    if content_type:
        headers["content-type"] = content_type
    if if_none_match:
        headers["if-none-match"] = if_none_match
    started = time.perf_counter()
    try:
        upstream = await client.request(
            method, f"{base}{path}", params=params, content=content, headers=headers
        )
    except httpx.HTTPError as exc:
        log.error(
            "upstream_call_failed",
            target=target,
            route=route,
            method=method,
            error_type=type(exc).__name__,
            duration_ms=round((time.perf_counter() - started) * 1000),
        )
        raise HTTPException(
            status_code=502, detail="The workflow service is not reachable"
        ) from None
    log.info(
        "upstream_called",
        target=target,
        route=route,
        method=method,
        status=upstream.status_code,
        upstream_error_code=_upstream_error_code(upstream) if upstream.status_code >= 400 else None,
        duration_ms=round((time.perf_counter() - started) * 1000),
    )
    if upstream.status_code >= 500:
        # The upstream's own text (an exception message, a hint about its internals) stays here.
        reference = correlation_headers().get(REQUEST_ID_HEADER, "")
        envelope = error_envelope(reference)
        out_headers: dict[str, str] = {}
        if upstream.status_code in _UNAVAILABLE_STATUSES:
            envelope["error"]["code"] = UPSTREAM_UNAVAILABLE
            if (retry_after := upstream.headers.get("retry-after")) is not None:
                out_headers["retry-after"] = retry_after
        return JSONResponse(envelope, status_code=upstream.status_code, headers=out_headers)
    out = Response(content=upstream.content, status_code=upstream.status_code)
    for name in _FORWARDED_RESPONSE_HEADERS:
        if (value := upstream.headers.get(name)) is not None:
            out.headers[name] = value
    return out


@router.get("/tasks")
@requires_any(*VIEW_PERMISSIONS)
async def list_tasks(request: Request, staff: Staff, client: Client) -> Response:
    """The tasks of the cases the person's tenants own. 422 for a query parameter the worker does
    not know."""
    if not set(request.query_params) <= _TASK_QUERY:
        raise HTTPException(status_code=422, detail="Unknown query parameter")
    return await _call(
        client, staff, "GET", "/tasks", route="tasks.list", params=dict(request.query_params)
    )


@router.get("/onboardings/{onboarding_id}/milestones")
@requires_any(*VIEW_PERMISSIONS)
async def handoff_readiness(onboarding_id: uuid.UUID, staff: Staff, client: Client) -> Response:
    """The handoff readiness of an onboarding: the milestones each function needs, and which are
    reached. The worker answers 404 for a case of another tenant."""
    return await _call(
        client,
        staff,
        "GET",
        f"/onboardings/{onboarding_id}/milestones",
        route="onboardings.milestones",
    )


@router.post("/tasks/{task_id}/approve")
@requires_any(*ACT_PERMISSIONS)
async def approve_task(
    task_id: uuid.UUID, request: Request, staff: Staff, client: Client
) -> Response:
    """Approve (or answer) a task. The worker answers 404 for a task of another tenant."""
    try:
        body: Any = json.loads(await request.body() or b"{}")
    except ValueError:
        raise HTTPException(status_code=422, detail="The body must be JSON") from None
    if not isinstance(body, dict):
        raise HTTPException(status_code=422, detail="The body must be a JSON object")
    body["actor"] = str(staff.user_uid)  # never the browser's word for who acted
    return await _call(
        client,
        staff,
        "POST",
        f"/tasks/{task_id}/approve",
        route="tasks.approve",
        content=json.dumps(body).encode(),
        content_type="application/json",
    )


@router.post("/tasks/{task_id}/assign")
@requires("task.reassign")
async def assign_task(
    task_id: uuid.UUID, request: Request, staff: Staff, client: Client
) -> Response:
    """Assign a department task to a specialist, or put it back in the lead's queue. Only the
    department's team lead may (the worker checks it); 404 for a task the person may not see."""
    try:
        body: Any = json.loads(await request.body() or b"{}")
    except ValueError:
        raise HTTPException(status_code=422, detail="The body must be JSON") from None
    if not isinstance(body, dict):
        raise HTTPException(status_code=422, detail="The body must be a JSON object")
    return await _call(
        client,
        staff,
        "POST",
        f"/tasks/{task_id}/assign",
        route="tasks.assign",
        content=json.dumps(body).encode(),
        content_type="application/json",
    )


@router.get("/cases/{case_id}/view")
@requires_any(*VIEW_PERMISSIONS)
async def case_view(case_id: uuid.UUID, staff: Staff, client: Client) -> Response:
    """The case as the person's role sees it (a department template, or the full case)."""
    return await _call(client, staff, "GET", f"/cases/{case_id}/view", route="cases.view")


@router.post("/cases/{case_id}/actions")
@requires_any(*CASE_ACTION_PERMISSIONS)
async def case_action(
    case_id: uuid.UUID, request: Request, staff: Staff, client: Client
) -> Response:
    """Hold, resume, cancel a case or answer one of its tasks. The worker checks the permission of
    the submitted action and answers 404 for a case the person may not see. The body is passed on
    without an ``actor``: the worker takes the person from ``X-Actor-Uid``."""
    try:
        body: Any = json.loads(await request.body() or b"{}")
    except ValueError:
        raise HTTPException(status_code=422, detail="The body must be JSON") from None
    if not isinstance(body, dict):
        raise HTTPException(status_code=422, detail="The body must be a JSON object")
    body.pop("actor", None)  # never the browser's word for who acted
    return await _call(
        client,
        staff,
        "POST",
        f"/cases/{case_id}/actions",
        route="cases.action",
        content=json.dumps(body).encode(),
        content_type="application/json",
    )


@router.get("/case-views")
@requires(CASE_VIEW_PERMISSION)
async def case_views(staff: Staff, client: Client) -> Response:
    """The department case view templates (administrator)."""
    return await _call(
        client, staff, "GET", "/case-views", route="case_views.list", configurator=True
    )


@router.get("/case-views/{code}")
@requires(CASE_VIEW_PERMISSION)
async def case_view_template(code: str, staff: Staff, client: Client) -> Response:
    if not _SEGMENT.fullmatch(code):
        raise HTTPException(status_code=404, detail="Not found")
    return await _call(
        client, staff, "GET", f"/case-views/{code}", route="case_views.get", configurator=True
    )


@router.put("/case-views/{code}/draft")
@requires(CASE_VIEW_PERMISSION)
async def save_case_view_draft(
    code: str, request: Request, staff: Staff, client: Client
) -> Response:
    if not _SEGMENT.fullmatch(code):
        raise HTTPException(status_code=404, detail="Not found")
    return await _call(
        client,
        staff,
        "PUT",
        f"/case-views/{code}/draft",
        route="case_views.save_draft",
        configurator=True,
        content=await request.body(),
        content_type="application/json",
    )


@router.post("/case-views/{code}/publish")
@requires(CASE_VIEW_PERMISSION)
async def publish_case_view(code: str, staff: Staff, client: Client) -> Response:
    if not _SEGMENT.fullmatch(code):
        raise HTTPException(status_code=404, detail="Not found")
    return await _call(
        client,
        staff,
        "POST",
        f"/case-views/{code}/publish",
        route="case_views.publish",
        configurator=True,
    )


@router.post("/outbox/{action_id}/retry")
@requires_any(*RETRY_PERMISSIONS)
async def retry_action(action_id: uuid.UUID, staff: Staff, client: Client) -> Response:
    """Send a dead-lettered action again, when the person's tenants own its case."""
    return await _call(client, staff, "POST", f"/outbox/{action_id}/retry", route="outbox.retry")


@router.api_route("/configurator/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@requires(CONFIGURATOR_PERMISSION)
async def configurator(path: str, request: Request, staff: Staff, client: Client) -> Response:
    """The workflow definition (draft, edit, validate, approve, publish), served by the
    configurator-service. It is shared by every tenant, so the permission is the gate. Every path
    segment is plain, so ``..`` or a query cannot reach another route."""
    segments = path.split("/")
    if not all(_SEGMENT.fullmatch(s) for s in segments):
        raise HTTPException(status_code=404, detail="Not found")
    return await _call(
        client,
        staff,
        request.method,
        f"/configurator/{path}",
        route="configurator",
        content=await request.body(),
        content_type=request.headers.get("content-type"),
        configurator=True,
    )
