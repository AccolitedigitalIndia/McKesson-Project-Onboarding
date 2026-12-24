"""The read API of the workflow runner: what it used to read from the ``config`` schema.

Flat lookups by key or by uid, and batches (``?uids=a,b,c``, at most 200), so that the runner can
replace a JOIN between its ``runtime`` tables and ``config`` with two calls. Every answer carries an
``ETag`` and a ``Cache-Control``:

* a **published workflow version never changes**: its snapshot is ``immutable`` (the runner may keep
  it for good, by uid), but only while the stored hash still matches the snapshot
  (``hash_matches``); a published version whose hash does not match is never cached;
* everything else is slow-changing configuration: ``max-age=60`` (the runner may keep it for a
  minute; ``If-None-Match`` answers 304).

Only the workflow runner calls these routes (``@trusted_service_for``): the Configurator's own
screens use ``/configurator/...`` through the staff BFF. Nothing here logs a value, only ids and the
route.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Annotated, Any

from authz_core import trusted_service_for
from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.callers import WORKFLOW_RUNNER
from app.case_views import CaseViewRepository
from app.db import get_session
from app.errors import ApiError
from app.repository.catalog import BATCH_LIMIT, CatalogRepository
from app.task_types import TaskTypeRepository

router = APIRouter(tags=["catalog"])
Session = Annotated[AsyncSession, Depends(get_session)]

MAX_AGE_SECONDS = 60
FOREVER_SECONDS = 31_536_000
# A version's snapshot is written when it is published and never again: retiring it changes only the
# status. So a published or retired snapshot (with a matching hash) is immutable.
FROZEN_SNAPSHOT_STATUSES = frozenset({"published", "retired"})
MAX_KEY_LENGTH = 200


def _uids(raw: str | None, name: str = "uids") -> list[uuid.UUID] | None:
    """``"<uuid>,<uuid>"`` to a list; None when the parameter was not sent. 422 on a bad id or on
    more than ``BATCH_LIMIT`` of them (the message never echoes the value)."""
    if raw is None:
        return None
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    if len(parts) > BATCH_LIMIT:
        raise ApiError(422, "too_many_ids", f"{name}: at most {BATCH_LIMIT} per call")
    try:
        return [uuid.UUID(p) for p in parts]
    except ValueError:
        raise ApiError(422, "bad_id", f"{name} must be a comma-separated list of ids") from None


def _keys(raw: str | None, name: str = "keys") -> list[str] | None:
    if raw is None:
        return None
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    if len(parts) > BATCH_LIMIT:
        raise ApiError(422, "too_many_keys", f"{name}: at most {BATCH_LIMIT} per call")
    if any(len(p) > MAX_KEY_LENGTH for p in parts):
        raise ApiError(422, "key_too_long", f"{name}: a key is at most {MAX_KEY_LENGTH} characters")
    return parts


def _matches(header: str | None, tag: str) -> bool:
    """Whether an ``If-None-Match`` header holds this ETag: a list, weak (``W/``) tags and ``*``."""
    if not header:
        return False
    for candidate in header.split(","):
        value = candidate.strip()
        if value == "*":
            return True
        if value.startswith("W/"):
            value = value[2:]
        if value == tag:
            return True
    return False


def reply(
    request: Request,
    payload: Any,
    *,
    seconds: int = MAX_AGE_SECONDS,
    immutable: bool = False,
    etag: str | None = None,
) -> Response:
    """The JSON answer with its cache headers; 304 when the caller already holds this version."""
    body = jsonable_encoder(payload)
    tag = (
        etag
        or hashlib.sha256(
            json.dumps(body, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()[:32]
    )
    quoted = f'"{tag}"'
    control = f"private, max-age={seconds}" + (", immutable" if immutable else "")
    if seconds == 0:
        control += ", no-cache"  # keep it, but ask again before use
    headers = {"ETag": quoted, "Cache-Control": control}
    if _matches(request.headers.get("if-none-match"), quoted):
        return Response(status_code=304, headers=headers)
    return JSONResponse(body, headers=headers)


# ------------------------------------------------------------------ workflow versions
@router.get("/workflow-versions")
@trusted_service_for(WORKFLOW_RUNNER)
async def versions(request: Request, session: Session, uids: str) -> Response:
    """Which workflow, version number and status each version is (a batch)."""
    found = await CatalogRepository(session).versions(_uids(uids) or [])
    # a version's status changes when it is approved, published or retired: ask again before use,
    # except when every version in the answer is published. A published version can still become
    # `retired` (a later release), so the long max-age can leave a stale status for up to its length
    settled = bool(found) and all(v["status"] == "published" for v in found)
    return reply(request, found, seconds=MAX_AGE_SECONDS if settled else 0)


@router.get("/workflow-versions/{version_uid}")
@trusted_service_for(WORKFLOW_RUNNER)
async def version(request: Request, session: Session, version_uid: uuid.UUID) -> Response:
    found = await CatalogRepository(session).versions([version_uid])
    if not found:
        raise ApiError(404, "version_not_found", "No such workflow version")
    # its status changes on approve, publish and retire: ask again before use unless it is
    # published (a published version can later become `retired`: a cached answer may be stale
    # for up to the max-age)
    return reply(
        request, found[0], seconds=MAX_AGE_SECONDS if found[0]["status"] == "published" else 0
    )


@router.get("/workflow-versions/{version_uid}/snapshot")
@trusted_service_for(WORKFLOW_RUNNER)
async def snapshot(request: Request, session: Session, version_uid: uuid.UUID) -> Response:
    """The pinned definition of a version, with the hash it was stored under and whether it still
    matches. A published or retired snapshot never changes: ``immutable``, keyed by its hash."""
    found = await CatalogRepository(session).snapshot(version_uid)
    if found is None:
        raise ApiError(404, "snapshot_not_found", "The workflow version has no snapshot")
    # Kept for good only when it is published or retired AND its hash still matches: the snapshot
    # is written at publish and retiring changes only the status (cases started on the version still
    # read it). A mismatch (a snapshot changed behind the hash) must be asked for again every time.
    frozen = bool(found["status"] in FROZEN_SNAPSHOT_STATUSES and found["hash_matches"])
    return reply(
        request,
        found,
        seconds=FOREVER_SECONDS if frozen else 0,
        immutable=frozen,
        etag=found["sha256"] if frozen else None,
    )


@router.get("/workflow-versions/{version_uid}/steps")
@trusted_service_for(WORKFLOW_RUNNER)
async def version_steps(request: Request, session: Session, version_uid: uuid.UUID) -> Response:
    return reply(request, await CatalogRepository(session).steps_of_version(version_uid))


@router.get("/workflow-versions/{version_uid}/milestones")
@trusted_service_for(WORKFLOW_RUNNER)
async def version_milestones(
    request: Request, session: Session, version_uid: uuid.UUID
) -> Response:
    return reply(request, await CatalogRepository(session).milestones_of_version(version_uid))


@router.get("/workflow-steps")
@trusted_service_for(WORKFLOW_RUNNER)
async def steps(request: Request, session: Session, uids: str) -> Response:
    """Code, name and scope of steps by uid (a batch)."""
    return reply(request, await CatalogRepository(session).steps(_uids(uids) or []))


# ------------------------------------------------------------------ customer types
@router.get("/customer-types")
@trusted_service_for(WORKFLOW_RUNNER)
async def customer_types(
    request: Request, session: Session, keys: str | None = None, uids: str | None = None
) -> Response:
    found = await CatalogRepository(session).customer_types(_keys(keys), _uids(uids))
    return reply(request, found)


@router.get("/customer-types/{customer_type_uid}/current-workflow-version")
@trusted_service_for(WORKFLOW_RUNNER)
async def current_workflow_version(
    request: Request,
    session: Session,
    customer_type_uid: uuid.UUID,
    for_child: Annotated[bool, Query()] = False,
) -> Response:
    """The published version a new onboarding of this customer type starts on (404: none)."""
    found = await CatalogRepository(session).current_version(customer_type_uid, for_child=for_child)
    if found is None:
        raise ApiError(404, "no_workflow_version", "No published workflow for this customer type")
    return reply(request, {"workflow_version_uid": found}, seconds=0)


# ------------------------------------------------------------------ events
@router.get("/event-definitions")
@trusted_service_for(WORKFLOW_RUNNER)
async def event_definitions(
    request: Request,
    session: Session,
    event_types: str | None = None,
    uids: str | None = None,
) -> Response:
    """Event definitions with their prerequisite actions (enabled, approved or published)."""
    found = await CatalogRepository(session).event_definitions(_keys(event_types), _uids(uids))
    return reply(request, found)


@router.get("/event-definitions/{event_type}")
@trusted_service_for(WORKFLOW_RUNNER)
async def event_definition(request: Request, session: Session, event_type: str) -> Response:
    found = await CatalogRepository(session).event_definitions([event_type])
    if not found:
        raise ApiError(404, "event_type_not_found", "No such event type")
    return reply(request, found[0])


@router.get("/restart-rules")
@trusted_service_for(WORKFLOW_RUNNER)
async def restart_rules(request: Request, session: Session) -> Response:
    return reply(request, await CatalogRepository(session).restart_rules())


# ------------------------------------------------------------------ parameters
@router.get("/parameters/{param_key}")
@trusted_service_for(WORKFLOW_RUNNER)
async def parameter(
    request: Request,
    session: Session,
    param_key: str,
    workflow_version_uid: uuid.UUID | None = None,
) -> Response:
    """A named setting: the scope of the version's workflow first, then ``foundation``."""
    found = await CatalogRepository(session).parameter(param_key, workflow_version_uid)
    if found is None:
        raise ApiError(404, "parameter_not_found", "No such parameter")
    return reply(request, found)


# ------------------------------------------------------------------ reference data
@router.get("/data-fields")
@trusted_service_for(WORKFLOW_RUNNER)
async def data_fields(
    request: Request, session: Session, keys: str | None = None, uids: str | None = None
) -> Response:
    return reply(request, await CatalogRepository(session).data_fields(_keys(keys), _uids(uids)))


@router.get("/document-types")
@trusted_service_for(WORKFLOW_RUNNER)
async def document_types(request: Request, session: Session, keys: str | None = None) -> Response:
    return reply(request, await CatalogRepository(session).document_types(_keys(keys)))


@router.get("/reason-codes")
@trusted_service_for(WORKFLOW_RUNNER)
async def reason_codes(
    request: Request, session: Session, scope: str | None = None, code_key: str | None = None
) -> Response:
    return reply(request, await CatalogRepository(session).reason_codes(scope, code_key))


@router.get("/sla-milestones")
@trusted_service_for(WORKFLOW_RUNNER)
async def sla_milestones(
    request: Request, session: Session, keys: str | None = None, uids: str | None = None
) -> Response:
    found = await CatalogRepository(session).sla_milestones(_keys(keys), _uids(uids))
    return reply(request, found)


@router.get("/adapter-operations")
@trusted_service_for(WORKFLOW_RUNNER)
async def adapter_operations(
    request: Request,
    session: Session,
    adapter_key: str | None = None,
    operation_key: str | None = None,
) -> Response:
    found = await CatalogRepository(session).adapter_operations(adapter_key, operation_key)
    return reply(request, found)


@router.get("/task-types")
@trusted_service_for(WORKFLOW_RUNNER)
async def task_types(request: Request, session: Session) -> Response:
    """Every task type (the runner alerts the department lead from them)."""
    return reply(request, [t.as_dict() for t in await TaskTypeRepository(session).all()])


@router.get("/task-types/resolve")
@trusted_service_for(WORKFLOW_RUNNER)
async def resolve_task_type(
    request: Request,
    session: Session,
    role: Annotated[str, Query(min_length=1, max_length=100)],
    title: Annotated[str, Query(min_length=1, max_length=400)],
) -> Response:
    """The code of the task type a new internal task of this role and title gets (null: none)."""
    return reply(request, {"code": await TaskTypeRepository(session).resolve(role, title)})


@router.get("/case-view-templates")
@trusted_service_for(WORKFLOW_RUNNER)
async def case_view_templates(
    request: Request, session: Session, roles: Annotated[str, Query(min_length=1, max_length=2000)]
) -> Response:
    """The published case view template of each role given that has one (each once): the runner
    builds the view of a case from them."""
    found = await CaseViewRepository(session).published_for_roles(_keys(roles) or [])
    return reply(request, found)


@router.get("/calendars/{key}")
@trusted_service_for(WORKFLOW_RUNNER)
async def calendar(key: str, request: Request, session: Session) -> Response:
    found = await CatalogRepository(session).calendar(key[:MAX_KEY_LENGTH])
    if found is None:
        raise ApiError(404, "calendar_not_found", "No such calendar")
    return reply(request, found)


@router.get("/notification-templates")
@trusted_service_for(WORKFLOW_RUNNER)
async def notification_templates(
    request: Request, session: Session, keys: str | None = None
) -> Response:
    return reply(request, await CatalogRepository(session).notification_templates(_keys(keys)))


@router.get("/notification-audiences")
@trusted_service_for(WORKFLOW_RUNNER)
async def notification_audiences(
    request: Request, session: Session, keys: str | None = None
) -> Response:
    return reply(request, await CatalogRepository(session).notification_audiences(_keys(keys)))
