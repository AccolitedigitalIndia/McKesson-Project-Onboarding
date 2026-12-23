"""The Configurator's portal settings: the intake wizard and the document rules per document type.

MK2-03-02. For an administrator, with no release:

``GET  /configurator/settings/intake/{customer_type}``  the published intake pages
``PUT  /configurator/settings/intake/{customer_type}``  publish a new set of pages
``GET  /configurator/settings/document-types``          the published rule of each type
``GET  /configurator/settings/document-types/{key}``    every version of one type's rule
``PUT  /configurator/settings/document-types/{key}/rule``              save a draft
``POST /configurator/settings/document-types/{key}/rule/{n}/publish``  publish version ``n``

The size and the allowed file types depend on the **document type**, not on the portal
(``mckesson_db.portal_settings``). A PUT saves a draft; publishing it makes it the rule of the type
and retires the one before, so an earlier version stays readable. The person who publishes must be
neither the person who saved the draft nor the last person who changed it (the Runner started
without sign-in is exempt: there is only one actor). Each change writes ``config.config_change_log``
and, through ``@audited`` (ADR-0012), the append-only ``audit.audit_log``.

Who may call: the staff BFF only (``@trusted_service_for``), for a person who holds
``configurator.access`` (the same gate as every other configurator route, read from the database
on each call). Anyone else is refused with a 403, before the body is read as settings.

The customer wizard and the upload checks read the same settings through the customer API
(``GET /settings/intake``, ``GET /settings/document-upload``). Nothing here logs a label or a
question: only ids, the customer type, the document type key, the version and counts.
"""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from audit_core import audited
from authz_core import trusted_service_for
from fastapi import APIRouter, Depends, Path
from mckesson_db.constants import SYSTEM_USER_UID
from mckesson_db.portal_settings import (
    DocumentRule,
    RuleError,
    customer_type_uid,
    load_document_rules,
    load_rule_versions,
    load_wizard,
    publish_rule,
    save_rule_draft,
    save_wizard,
    unknown_data_fields,
)
from mckesson_logging import get_logger
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.callers import BFF_INTERNAL
from app.db import get_session
from app.deps import Actor, needs_any
from app.errors import ApiError
from app.permissions import CONFIGURATOR
from app.settings_models import (
    KEY,
    DocumentRuleIn,
    DocumentRuleList,
    DocumentRuleOut,
    DocumentRuleVersions,
    IntakeSaved,
    IntakeSettingsIn,
    IntakeSettingsOut,
    RuleDraftSaved,
    RulePublished,
)

log = get_logger(__name__)
who = needs_any(*CONFIGURATOR)
router = APIRouter(
    prefix="/configurator/settings", tags=["configurator"], dependencies=[Depends(who)]
)
Session = Annotated[AsyncSession, Depends(get_session)]
Who = Annotated[Actor | None, Depends(who)]
CustomerType = Annotated[str, Path(pattern=KEY, max_length=60)]
TypeKey = Annotated[str, Path(pattern=KEY, max_length=60)]
VersionNo = Annotated[int, Path(ge=1)]


def _author(actor: Actor | None) -> uuid.UUID:
    """The person recorded as the author. The local Runner has no sign-in: the system user."""
    return actor.uid if actor is not None and actor.uid is not None else SYSTEM_USER_UID


# What each audit record keeps (ADR-0012, MPL-1184): ids, versions and limits, never a label or a
# name. The decorator reads these before and after the route and records only what changed.
async def _wizard_for_audit(session: AsyncSession, customer_type: str) -> dict[str, Any] | None:
    found = await load_wizard(session, customer_type)
    if found is None:
        return None
    return {
        "version_no": found.version_no,
        "steps": [
            {
                "key": step["key"],
                "kind": step["kind"],
                "questions": [
                    {"field_key": q["field_key"], "required": q["required"]}
                    for q in step["questions"]
                ],
            }
            for step in found.steps
        ],
    }


async def _rule_for_audit(
    session: AsyncSession, type_key: str, status: str
) -> dict[str, Any] | None:
    row = (
        (
            await session.execute(
                text(
                    "SELECT v.version_no, v.status, v.max_file_size_bytes, v.content_type_rule "
                    "FROM config.document_type_version v "
                    "JOIN config.document_type t ON t.uid = v.document_type_uid "
                    "WHERE t.type_key = :k AND v.status = :s"
                ),
                {"k": type_key, "s": status},
            )
        )
        .mappings()
        .first()
    )
    return None if row is None else dict(row)


async def _draft_rule_for_audit(session: AsyncSession, type_key: str) -> dict[str, Any] | None:
    return await _rule_for_audit(session, type_key, "draft")


async def _published_rule_for_audit(session: AsyncSession, type_key: str) -> dict[str, Any] | None:
    return await _rule_for_audit(session, type_key, "published")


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
    found = await load_wizard(session, customer_type)
    if found is None:
        raise ApiError(
            404, "intake_settings_not_found", "No intake settings are saved for this customer type"
        )
    return IntakeSettingsOut(
        customer_type=customer_type, version_no=found.version_no, steps=found.steps
    )


@router.put("/intake/{customer_type}", response_model=IntakeSaved)
@trusted_service_for(BFF_INTERNAL)
@audited(
    entity="intake_wizard",
    action="publish",
    load=_wizard_for_audit,
    session=get_session,
    entity_uid="customer_type",
)
async def save_intake(
    customer_type: CustomerType, body: IntakeSettingsIn, session: Session, actor: Who
) -> IntakeSaved:
    type_uid = await customer_type_uid(session, customer_type)
    if type_uid is None:
        raise ApiError(404, "unknown_customer_type", "No customer type has this key")
    missing_fields = await unknown_data_fields(session, body.referenced_fields())
    if missing_fields:
        raise ApiError(422, "unknown_data_field", f"No data field has the key {missing_fields[0]}")
    author = _author(actor)
    try:
        version = await save_wizard(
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


# ------------------------------------------------------------------------------- document rules
def _rule_out(found: DocumentRule) -> DocumentRuleOut:
    return DocumentRuleOut(
        document_type=found.type_key,
        name=found.name,
        version_no=found.version_no,
        status=found.status,
        max_file_bytes=found.max_file_bytes,
        allowed_content_types=list(found.allowed_content_types),
        allowed_extensions=list(found.allowed_extensions),
    )


def _rule_error(exc: RuleError) -> ApiError:
    status = {"unknown_document_type": 404, "rule_not_found": 404}.get(exc.code, 409)
    return ApiError(status, exc.code, exc.message)


@router.get("/document-types", response_model=DocumentRuleList)
@trusted_service_for(BFF_INTERNAL)
async def read_document_rules(session: Session, actor: Who) -> DocumentRuleList:
    """The published rule of every document type that has one."""
    return DocumentRuleList(
        document_types=[_rule_out(r) for r in await load_document_rules(session)]
    )


@router.get("/document-types/{type_key}", response_model=DocumentRuleVersions)
@trusted_service_for(BFF_INTERNAL)
async def read_document_rule_versions(
    type_key: TypeKey, session: Session, actor: Who
) -> DocumentRuleVersions:
    """Every version (draft, published, retired) of one document type's rule, newest first."""
    versions = await load_rule_versions(session, type_key)
    if not versions:
        raise ApiError(404, "unknown_document_type", "No document type has this key")
    return DocumentRuleVersions(document_type=type_key, versions=[_rule_out(v) for v in versions])


@router.put("/document-types/{type_key}/rule", response_model=RuleDraftSaved)
@trusted_service_for(BFF_INTERNAL)
@audited(
    entity="document_type_rule",
    action="update",
    load=_draft_rule_for_audit,
    session=get_session,
    entity_uid="type_key",
)
async def save_document_rule(
    type_key: TypeKey, body: DocumentRuleIn, session: Session, actor: Who
) -> RuleDraftSaved:
    """Save a draft of this document type's rule. It applies to nothing until it is published."""
    author = _author(actor)
    try:
        version = await save_rule_draft(
            session,
            author,
            type_key,
            max_file_bytes=body.max_file_bytes,
            allowed_content_types=body.allowed_content_types,
        )
        await session.commit()
    except RuleError as exc:
        await session.rollback()
        raise _rule_error(exc) from None
    except IntegrityError:
        await session.rollback()
        log.warning("document_rule_conflict", document_type=type_key)
        raise _conflict() from None
    log.info(
        "document_rule_draft_saved",
        document_type=type_key,
        version_no=version,
        max_file_bytes=body.max_file_bytes,
        type_count=len(body.allowed_content_types),
        user_id=str(author),
    )
    return RuleDraftSaved(document_type=type_key, version_no=version)


@router.post("/document-types/{type_key}/rule/{version_no}/publish", response_model=RulePublished)
@trusted_service_for(BFF_INTERNAL)
@audited(
    entity="document_type_rule",
    action="publish",
    load=_published_rule_for_audit,
    session=get_session,
    entity_uid="type_key",
)
async def publish_document_rule(
    type_key: TypeKey, version_no: VersionNo, session: Session, actor: Who
) -> RulePublished:
    """Make a draft the rule of the document type. The one published before is retired."""
    author = _author(actor)
    try:
        await publish_rule(
            session,
            author,
            type_key,
            version_no,
            check_approver=actor is not None and actor.uid is not None,
        )
        await session.commit()
    except RuleError as exc:
        await session.rollback()
        raise _rule_error(exc) from None
    except IntegrityError:
        await session.rollback()
        log.warning("document_rule_conflict", document_type=type_key)
        raise _conflict() from None
    log.info(
        "document_rule_published",
        document_type=type_key,
        version_no=version_no,
        user_id=str(author),
    )
    return RulePublished(document_type=type_key, version_no=version_no)
