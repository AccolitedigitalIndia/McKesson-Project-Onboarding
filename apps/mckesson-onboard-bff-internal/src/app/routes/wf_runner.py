"""The Workflow Test Console's proxy (a dev and demo tool), served through the staff BFF.

``/wfr/**`` carries the calls the console (web-internal, ``/internal/admin/console``)
makes to the workflow runner. The browser sends no token and no tenant header: this service adds
both (the person's tenants, read from the database), and whatever the browser sends for them is
dropped.

Off unless ``WF_RUNNER_UI=true`` (the routes do not exist otherwise: 404), and only for staff who
may manage roles or hold the ``wf_runner`` role (dev and QA only), because the console can raise any
event and move an onboarding's clock. The worker must run with ``WORKER_CONSOLE_API=true`` too, else
it answers 404.

``/wfr/configurator/**`` (the Configurator tab) is not the worker's: it goes to the
configurator-service, which asks the user-service for ``configurator.access`` on every call; this
proxy needs that permission too (on top of the gate above) and answers 403 without it. All the
other paths go to the worker. Each first segment is served with its own methods only
(``_ALLOWED``): any other method is a 405.
"""

from __future__ import annotations

import re

from app.deps import Staff
from app.env_guard import switch_is_on
from app.routes.workflow import CONFIGURATOR_PERMISSION, Client, _call
from authz_core import requires_any
from fastapi import APIRouter, HTTPException, Request, Response
from mckesson_logging import AccessDenied

# The administrator, or a person with the wf_runner role. The role and its permission are created by
# WFRUNNER_0001 in dev and QA only and exist in no other environment.
RUNNER_PERMISSIONS = ("roles.manage", "wf_runner.access")
_SEGMENT = re.compile(r"[A-Za-z0-9_-]+")
_READ = frozenset({"GET"})
_READ_OR_ACT = frozenset({"GET", "POST"})
_ALL = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE"})
# The first segments of the routes the console uses, and the methods each one is served with
# (what the worker and the configurator-service really offer): nothing else is reachable from here,
# so a method a segment does not serve is refused here with a 405, not left to the callee.
_ALLOWED: dict[str, frozenset[str]] = {
    "tasks": _READ_OR_ACT,  # GET /tasks, POST /tasks/{id}/approve
    "events": frozenset({"POST"}),
    "outbox": _READ_OR_ACT,  # GET /outbox, POST /outbox/{id}/retry
    "documents": frozenset({"POST"}),  # POST /documents/upload
    "configurator": _ALL,  # the configurator-service's own routes
    # TODO: route /cases via mckesson-onboard-case-service once it is ready (PR 106 introduces that
    # service); today WFR owns the cases.
    "cases": _READ_OR_ACT,  # see _case_route_exists below
    "start-options": _READ,
    "salesforce-id": _READ,
    "customer-name": _READ,
    "tenant-code": _READ,
    "inbox": _READ,
    "onboardings": _READ,  # handoff readiness: GET /onboardings/{id}/milestones
    "staff": _READ,  # who holds a role, for the task owner picker: GET /staff?role=
}
# Below `cases` only these routes exist: GET /cases, /cases/{id} and /cases/{id}/rules, POST on
# /cases/{id}/trash, /restore and /move-time, and POST /cases/{id}/rules/simulate. Anything else
# under `cases` stops here.
_CASE_ACTIONS = frozenset({"trash", "restore", "move-time"})
_BASE = "/wfr"

router = APIRouter(tags=["wf-runner"], include_in_schema=False)


def _case_route_exists(method: str, segments: list[str]) -> bool:
    if len(segments) == 1:
        return method == "GET"  # the list
    if len(segments) == 2:
        return method == "GET"  # one case
    if len(segments) == 3:
        if method == "GET":
            return segments[2] == "rules"  # the rule trace
        return method == "POST" and segments[2] in _CASE_ACTIONS
    return method == "POST" and segments[2:] == ["rules", "simulate"]  # what-if, read only


def enabled() -> bool:
    return switch_is_on("WF_RUNNER_UI")  # refuses to boot outside local, dev and qa


@router.api_route(_BASE + "/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@requires_any(*RUNNER_PERMISSIONS)
async def api(path: str, request: Request, staff: Staff, client: Client) -> Response:
    segments = path.split("/")
    if not all(_SEGMENT.fullmatch(s) for s in segments) or segments[0] not in _ALLOWED:
        raise HTTPException(status_code=404, detail="Not found")
    allowed = _ALLOWED[segments[0]]
    if request.method not in allowed:
        raise HTTPException(
            status_code=405,
            detail="Method not allowed",
            headers={"Allow": ", ".join(sorted(allowed))},
        )
    if segments[0] == "cases" and not _case_route_exists(request.method, segments):
        raise HTTPException(status_code=404, detail="Not found")
    configurator = segments[0] == "configurator"
    if configurator and not staff.has(CONFIGURATOR_PERMISSION):
        # The configurator-service asks for it again; checking it here as well means the gate this
        # route declares is not the only word, and a refusal does not need a round trip.
        raise AccessDenied("missing_permission", reason="missing_permission")
    return await _call(
        client,
        staff,
        request.method,
        f"/{path}",
        route="wf_runner.api",
        params=request.query_params.multi_items(),
        content=await request.body(),
        content_type=request.headers.get("content-type"),
        if_none_match=request.headers.get("if-none-match") if configurator else None,
        configurator=configurator,
    )
