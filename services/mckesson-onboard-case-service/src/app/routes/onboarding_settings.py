"""The onboarding settings (MPL-1081 / MPL-1082): read, add and change what an onboarding case needs
to start, without a release.

Two kinds of caller. The workflow runner reads ``GET /onboarding-settings/current`` for every case
it
evaluates. The staff BFF (``bff-internal``) serves the settings screen: it has checked
``configurator.access`` and sends the person in ``X-Actor-Uid``; this service reads that person's
permission from the database again and attributes every write to them (400 ``actor_required``, 403
without the permission). The settings are global configuration: no route here touches a case or a
tenant's data.

``GET  /onboarding-settings/current``                       ``{version_no, settings}`` (runner, BFF)
``GET  /onboarding-settings``             everything the onboarding settings can change, in one read
``GET  /onboarding-settings/history``                      versions, newest first (``?include=log``)
``GET  /onboarding-settings/versions/{n}``                  one version with its document
``PUT  /onboarding-settings``                               replace the document: a new version
``PATCH /onboarding-settings``                              change sections: a new version
``POST /onboarding-settings/held/{n}/release``             a held version goes live (another person)
``POST /onboarding-settings/held/{n}/reject``               a held version is refused, with a reason
``GET|POST /onboarding-settings/rejection-reasons``, ``PATCH
.../rejection-reasons/{scope}/{code_key}``
``GET /onboarding-settings/core-data-fields``, ``PATCH .../core-data-fields/{field_key}``
``GET /onboarding-settings/workflow-versions``          read only (changes by publishing a workflow)

A save answers 201 ``applied`` (a new current version), 202 ``held`` (made after the freeze date:
stored, not live), or 200 ``unchanged`` (identical to the current document: no version made).
``?base_version_no=N`` on PUT / PATCH makes the save conditional: 409 ``conflict`` if the current
version is no longer N. Refusals are 422 with a stable ``code`` (``release_check_required``,
``intake_only_field``, ``unknown_field``, ``unknown_template``, ``lookup_exceeds_send_budget``).
"""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from audit_core import audited
from authz_core import trusted_service_for
from fastapi import APIRouter, Depends, Query, Response
from shared_api.onboarding_settings import (
    SECTIONS,
    CoreDataField,
    CoreDataFieldPatch,
    CurrentSettings,
    HistoryOut,
    OnboardingSettings,
    OnboardingSettingsOverview,
    OnboardingSettingsPatch,
    RejectBody,
    RejectionReason,
    RejectionReasonNew,
    RejectionReasonPatch,
    SaveResult,
    VersionOut,
    WorkflowVersionOut,
)

from app.callers import BFF_INTERNAL, WORKFLOW_RUNNER
from app.db import get_session
from app.deps import get_onboarding_settings_service, needs_any
from app.errors import ApiError
from app.onboarding_settings_service import OnboardingSettingsService
from app.permissions import CONFIGURATOR

router = APIRouter(prefix="/onboarding-settings", tags=["onboarding-settings"])

Service = Annotated[OnboardingSettingsService, Depends(get_onboarding_settings_service)]
# Who is acting, checked against the database on every call (configurator.access).
Actor = Annotated[uuid.UUID, Depends(needs_any(*CONFIGURATOR))]
BaseVersion = Annotated[int | None, Query(ge=0)]

_STATUS = {"applied": 201, "held": 202, "unchanged": 200}


# What the audit record (ADR-0012, ``@audited``) keeps. The settings are global configuration, so
# the record holds the document and the held version numbers, never a person's data. The routes
# that change a version are told apart by the state before and after: a held save changes the list
# of held versions, a release changes the current one.
async def load_settings(service: Service) -> dict[str, object]:
    return await service.audit_settings()


async def load_reason_by_body(
    service: Service, body: RejectionReasonNew
) -> dict[str, object] | None:
    return await service.audit_reason(body.scope, body.code_key)


async def load_reason(service: Service, scope: str, code_key: str) -> dict[str, object] | None:
    return await service.audit_reason(scope, code_key)


async def load_core_field(service: Service, field_key: str) -> dict[str, object] | None:
    return await service.audit_field(field_key)


def _saved(result: SaveResult, response: Response) -> SaveResult:
    response.status_code = _STATUS[result.state]
    return result


@router.get("/current", response_model=CurrentSettings)
@trusted_service_for(WORKFLOW_RUNNER, BFF_INTERNAL)
async def current_settings(service: Service) -> CurrentSettings:
    """The current version and its document (the defaults as version 0 when there is none)."""
    return await service.current()


@router.get("", response_model=OnboardingSettingsOverview)
@trusted_service_for(BFF_INTERNAL)
async def overview(service: Service, actor: Actor) -> OnboardingSettingsOverview:
    return await service.overview()


@router.get("/history", response_model=HistoryOut)
@trusted_service_for(BFF_INTERNAL)
async def history(
    service: Service,
    actor: Actor,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    include: Annotated[Literal["log"] | None, Query()] = None,
) -> HistoryOut:
    return await service.history(limit, offset, include_log=include == "log")


@router.get("/versions/{version_no}", response_model=VersionOut)
@trusted_service_for(BFF_INTERNAL)
async def get_version(version_no: int, service: Service, actor: Actor) -> VersionOut:
    return await service.get_version(version_no)


@router.put("", response_model=SaveResult)
@trusted_service_for(BFF_INTERNAL)
@audited(
    entity="onboarding_settings",
    action="update",
    load=load_settings,
    session=get_session,
    entity_uid="key",
)
async def put_settings(
    body: OnboardingSettings,
    service: Service,
    actor: Actor,
    response: Response,
    base_version_no: BaseVersion = None,
) -> SaveResult:
    """Replace the whole document (safe to repeat: the same document makes no new version).

    Every section must be sent: a missing one would silently reset to its default."""
    missing = [s for s in SECTIONS if s not in body.model_fields_set]
    if missing:
        raise ApiError(
            422,
            "validation_error",
            f"Invalid request: PUT needs every section: {', '.join(missing)}",
        )
    return _saved(await service.save(actor, body, base_version_no=base_version_no), response)


@router.patch("", response_model=SaveResult)
@trusted_service_for(BFF_INTERNAL)
@audited(
    entity="onboarding_settings",
    action="update",
    load=load_settings,
    session=get_session,
    entity_uid="key",
)
async def patch_settings(
    body: OnboardingSettingsPatch,
    service: Service,
    actor: Actor,
    response: Response,
    base_version_no: BaseVersion = None,
) -> SaveResult:
    """Change the sections named (``lookups`` by source; every other section as a whole)."""
    return _saved(await service.patch(actor, body, base_version_no=base_version_no), response)


@router.post("/held/{version_no}/release", response_model=SaveResult)
@trusted_service_for(BFF_INTERNAL)
@audited(
    entity="onboarding_settings",
    action="approve",
    load=load_settings,
    session=get_session,
    entity_uid="key",
)
async def release_held(version_no: int, service: Service, actor: Actor) -> SaveResult:
    """Make a held version current. 409 ``same_person`` (its author cannot), 409 ``not_held``."""
    return await service.release(actor, version_no)


@router.post("/held/{version_no}/reject", response_model=VersionOut)
@trusted_service_for(BFF_INTERNAL)
@audited(
    entity="onboarding_settings",
    action="status_change",
    load=load_settings,
    session=get_session,
    entity_uid="key",
)
async def reject_held(
    version_no: int, body: RejectBody, service: Service, actor: Actor
) -> VersionOut:
    return await service.reject(actor, version_no, body.reason)


@router.get("/rejection-reasons", response_model=list[RejectionReason])
@trusted_service_for(BFF_INTERNAL)
async def list_reasons(service: Service, actor: Actor) -> list[RejectionReason]:
    return await service.reasons()


@router.post("/rejection-reasons", response_model=RejectionReason, status_code=201)
@trusted_service_for(BFF_INTERNAL)
@audited(
    entity="reason_code",
    action="create",
    load=load_reason_by_body,
    session=get_session,
    entity_uid="key",
)
async def add_reason(body: RejectionReasonNew, service: Service, actor: Actor) -> RejectionReason:
    """409 ``already_exists``, 409 ``frozen``. There is no delete: cases refer to the reasons."""
    return await service.add_reason(actor, body)


@router.patch("/rejection-reasons/{scope}/{code_key}", response_model=RejectionReason)
@trusted_service_for(BFF_INTERNAL)
@audited(
    entity="reason_code", action="update", load=load_reason, session=get_session, entity_uid="key"
)
async def rename_reason(
    scope: Literal["cancel", "hold"],
    code_key: str,
    body: RejectionReasonPatch,
    service: Service,
    actor: Actor,
) -> RejectionReason:
    return await service.rename_reason(actor, scope, code_key, body.name)


@router.get("/core-data-fields", response_model=list[CoreDataField])
@trusted_service_for(BFF_INTERNAL)
async def list_core_fields(service: Service, actor: Actor) -> list[CoreDataField]:
    return await service.core_fields()


@router.patch("/core-data-fields/{field_key}", response_model=CoreDataField)
@trusted_service_for(BFF_INTERNAL)
@audited(
    entity="data_field",
    action="update",
    load=load_core_field,
    session=get_session,
    entity_uid="key",
)
async def patch_core_field(
    field_key: str, body: CoreDataFieldPatch, service: Service, actor: Actor
) -> CoreDataField:
    """The label, ``lockable`` and ``inherit`` of a field the start event carries (404
    ``field_not_found`` for any other; 409 ``frozen``)."""
    return await service.patch_field(actor, field_key, body)


@router.get("/workflow-versions", response_model=list[WorkflowVersionOut])
@trusted_service_for(BFF_INTERNAL)
async def workflow_versions(service: Service, actor: Actor) -> list[WorkflowVersionOut]:
    """Each customer type and the published workflow version a new case of it starts on. Read
    only: it changes by publishing a workflow in the Configurator."""
    return await service.workflow_versions()
