"""The Configurator's portal settings: the intake settings and the document upload settings.

MK2-03-02. Read, save and update, for an administrator, with no release:

``GET /configurator/settings/intake/{customer_type}``    the saved steps of the intake wizard
``PUT /configurator/settings/intake/{customer_type}``    save the first version, or a new one
``GET /configurator/settings/document-upload``           the largest file and the allowed types
``PUT /configurator/settings/document-upload``           save the first version, or a new one

Both are **versioned** (``mckesson_db.portal_settings``): a PUT never edits a row, it adds the next
version and makes it current, so "save" and "update" are the same call and an earlier version
stays readable. Each PUT also writes ``config.config_change_log``.

Who may call: the staff BFF only (``@trusted_service_for``), for a person who holds
``configurator.access`` (the same gate as every other configurator route, read from the database
on each call). Anyone else is refused with a 403, before the body is read as settings.

The customer wizard and the upload checks read the same settings through the customer API
(``GET /settings/intake``, ``GET /settings/document-upload``). Nothing here logs a label or a
question: only ids, the customer type, the version and counts.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from authz_core import trusted_service_for
from fastapi import APIRouter, Depends, Path
from mckesson_db.constants import SYSTEM_USER_UID
from mckesson_db.portal_settings import (
    DEFAULT_UPLOAD_SETTINGS,
    UploadSettings,
    customer_type_uid,
    load_intake_settings,
    load_upload_settings,
    save_intake_settings,
    save_upload_settings,
    unknown_data_fields,
    unknown_document_types,
)
from mckesson_logging import get_logger
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.callers import BFF_INTERNAL
from app.db import get_session
from app.deps import Actor, needs_any
from app.errors import ApiError
from app.permissions import CONFIGURATOR
from app.settings_models import (
    KEY,
    IntakeSaved,
    IntakeSettingsIn,
    IntakeSettingsOut,
    UploadSaved,
    UploadSettingsIn,
    UploadSettingsOut,
)

log = get_logger(__name__)
who = needs_any(*CONFIGURATOR)
router = APIRouter(
    prefix="/configurator/settings", tags=["configurator"], dependencies=[Depends(who)]
)
Session = Annotated[AsyncSession, Depends(get_session)]
Who = Annotated[Actor | None, Depends(who)]
CustomerType = Annotated[str, Path(pattern=KEY, max_length=60)]


def _author(actor: Actor | None) -> uuid.UUID:
    """The person recorded as the author. The local Runner has no sign-in: the system user."""
    return actor.uid if actor is not None and actor.uid is not None else SYSTEM_USER_UID


def _conflict() -> ApiError:
    return ApiError(
        409,
        "settings_conflict",
        "The settings were changed by someone else while you were saving. Read them again.",
    )


# ------------------------------------------------------------------------------------- intake
@router.get("/intake/{customer_type}", response_model=IntakeSettingsOut)
@trusted_service_for(BFF_INTERNAL)
async def read_intake(
    customer_type: CustomerType, session: Session, actor: Who
) -> IntakeSettingsOut:
    if await customer_type_uid(session, customer_type) is None:
        raise ApiError(404, "unknown_customer_type", "No customer type has this key")
    found = await load_intake_settings(session, customer_type)
    if found is None:
        raise ApiError(
            404, "intake_settings_not_found", "No intake settings are saved for this customer type"
        )
    return IntakeSettingsOut(
        customer_type=customer_type, version_no=found.version_no, steps=found.steps
    )


@router.put("/intake/{customer_type}", response_model=IntakeSaved)
@trusted_service_for(BFF_INTERNAL)
async def save_intake(
    customer_type: CustomerType, body: IntakeSettingsIn, session: Session, actor: Who
) -> IntakeSaved:
    type_uid = await customer_type_uid(session, customer_type)
    if type_uid is None:
        raise ApiError(404, "unknown_customer_type", "No customer type has this key")
    missing_fields = await unknown_data_fields(session, body.referenced_fields())
    if missing_fields:
        raise ApiError(422, "unknown_data_field", f"No data field has the key {missing_fields[0]}")
    missing_documents = await unknown_document_types(session, body.referenced_documents())
    if missing_documents:
        raise ApiError(
            422, "unknown_document_type", f"No document type has the key {missing_documents[0]}"
        )
    author = _author(actor)
    try:
        version = await save_intake_settings(
            session,
            author,
            customer_type_uid=type_uid,
            steps=body.steps_json(),
        )
        await session.commit()
    except IntegrityError:
        await session.rollback()
        log.warning("intake_settings_conflict", customer_type=customer_type)
        raise _conflict() from None
    log.info(
        "intake_settings_saved",
        customer_type=customer_type,
        version_no=version,
        step_count=len(body.steps),
        user_id=str(author),
    )
    return IntakeSaved(customer_type=customer_type, version_no=version, created=version == 1)


# ---------------------------------------------------------------------------- document upload
def _upload_out(found: UploadSettings) -> UploadSettingsOut:
    return UploadSettingsOut(
        version_no=found.version_no,
        max_file_bytes=found.max_file_bytes,
        allowed_content_types=list(found.allowed_content_types),
        allowed_extensions=list(found.allowed_extensions),
        is_default=found.is_default,
    )


@router.get("/document-upload", response_model=UploadSettingsOut)
@trusted_service_for(BFF_INTERNAL)
async def read_document_upload(session: Session, actor: Who) -> UploadSettingsOut:
    """The saved settings, or the built-in values (``is_default``) when none was ever saved."""
    return _upload_out(await load_upload_settings(session) or DEFAULT_UPLOAD_SETTINGS)


@router.put("/document-upload", response_model=UploadSaved)
@trusted_service_for(BFF_INTERNAL)
async def save_document_upload(body: UploadSettingsIn, session: Session, actor: Who) -> UploadSaved:
    author = _author(actor)
    try:
        version = await save_upload_settings(
            session,
            author,
            max_file_bytes=body.max_file_bytes,
            allowed_content_types=body.allowed_content_types,
        )
        await session.commit()
    except IntegrityError:
        await session.rollback()
        log.warning("document_upload_settings_conflict")
        raise _conflict() from None
    log.info(
        "document_upload_settings_saved",
        version_no=version,
        max_file_bytes=body.max_file_bytes,
        type_count=len(body.allowed_content_types),
        user_id=str(author),
    )
    return UploadSaved(version_no=version, created=version == 1)
