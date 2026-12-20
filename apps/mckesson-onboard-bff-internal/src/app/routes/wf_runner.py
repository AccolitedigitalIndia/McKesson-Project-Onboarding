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
configurator-service, which asks the user-service for ``configurator.access`` on every call. All the
other paths go to the worker.
"""

from __future__ import annotations

import os
import re

from app.deps import Staff
from app.routes.workflow import Client, _call
from authz_core import requires_any
from fastapi import APIRouter, HTTPException, Request, Response

# The administrator, or a person with the wf_runner role. The role and its permission are created by
# WFRUNNER_0001 in dev and QA only and exist in no other environment.
RUNNER_PERMISSIONS = ("roles.manage", "wf_runner.access")
_SEGMENT = re.compile(r"[A-Za-z0-9_-]+")
# The first segments of the worker routes the console uses: nothing else is reachable from here.
_ALLOWED = {
    "tasks",
    "events",
    "outbox",
    "documents",
    "configurator",
    # TODO: route /cases via mckesson-onboard-case-service once it is ready (PR 106 introduces that
    # service); today WFR owns the cases.
    "cases",  # the console views: GET /cases, /cases/{id}/trash and the like
    "event-types",
    "start-options",
    "salesforce-id",
    "tenant-code",
    "inbox",
    "onboardings",  # handoff readiness: GET /onboardings/{id}/milestones
    "staff",  # who holds a role, for the task owner picker: GET /staff?role=
}
_BASE = "/wfr"

router = APIRouter(tags=["wf-runner"], include_in_schema=False)


def enabled() -> bool:
    return (os.getenv("WF_RUNNER_UI") or "").strip().lower() == "true"


@router.api_route(_BASE + "/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
@requires_any(*RUNNER_PERMISSIONS)
async def api(path: str, request: Request, staff: Staff, client: Client) -> Response:
    segments = path.split("/")
    if not all(_SEGMENT.fullmatch(s) for s in segments) or segments[0] not in _ALLOWED:
        raise HTTPException(status_code=404, detail="Not found")
    return await _call(
        client,
        staff,
        request.method,
        f"/{path}",
        route="wf_runner.api",
        params=dict(request.query_params),
        content=await request.body(),
        content_type=request.headers.get("content-type"),
        configurator=segments[0] == "configurator",
    )
