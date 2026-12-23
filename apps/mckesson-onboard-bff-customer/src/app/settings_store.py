"""Reads the saved intake settings and the document upload rules (MK2-03-02).

The settings live in the ``config`` schema and an administrator saves them through the Workflow
Runner's configurator (``mckesson_db.portal_settings`` is the one place that reads and writes the
tables). This module is the customer API's read side.

The upload rules depend on the **document type** (``config.document_type_version``):

* No database configured (local, in-memory mode): there are no saved rules. The upload is checked
  against the built-in ones (``DEFAULT_MAX_FILE_BYTES`` and every supported type, the values that
  used to be written in code), whatever the document type, and there are no intake settings.
* A database is configured: the upload must name a known ``document_type`` (422 if it does not),
  and that type must have a published rule. A type with no published rule refuses the upload (503):
  a customer is never checked against a rule nobody chose.
* A database is configured but the read fails: 503. A store error never turns into a silent
  fallback.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass

from app.db.engine import get_sessionmaker, is_db_enabled
from fastapi import HTTPException
from mckesson_db.portal_settings import (
    DEFAULT_MAX_FILE_BYTES,
    SUPPORTED_UPLOAD_TYPES,
    DocumentRule,
    WizardSettings,
    document_type_uid,
    load_document_rule,
    load_document_rules,
    load_wizard,
    published_version_uid,
    rule_regex,
)
from mckesson_logging import get_logger
from sqlalchemy.exc import SQLAlchemyError

log = get_logger(__name__)

_NO_RULES = "Upload rules for this document type are not configured"


def _ms(started: float) -> int:
    return round((time.monotonic() - started) * 1000)


@dataclass(frozen=True)
class UploadRule:
    """The rule an upload is checked against, and the rows it came from (None: no database)."""

    rule: DocumentRule
    document_type_uid: uuid.UUID | None = None
    version_uid: uuid.UUID | None = None


def _built_in_rule(document_type: str | None) -> DocumentRule:
    return DocumentRule(
        type_key=document_type or "",
        name=document_type or "",
        version_no=0,
        max_file_bytes=DEFAULT_MAX_FILE_BYTES,
        content_type_rule=rule_regex(SUPPORTED_UPLOAD_TYPES),
    )


def rule_for_untyped_upload() -> UploadRule:
    """The rule of an upload that names neither a document type nor a case (the current web page).
    Such a file is checked and answered as before MK2-03-02, and is not stored or recorded."""
    return UploadRule(rule=_built_in_rule(None))


async def upload_rule_for(document_type: str | None) -> UploadRule:
    """The published rule of ``document_type``, for the upload route to check a file against."""
    if not is_db_enabled():
        return UploadRule(rule=_built_in_rule(document_type))
    if not document_type:
        raise HTTPException(status_code=422, detail="document_type is required")
    started = time.monotonic()
    try:
        async with get_sessionmaker()() as session:
            type_uid = await document_type_uid(session, document_type)
            rule = await load_document_rule(session, document_type) if type_uid else None
            version_uid = await published_version_uid(session, document_type) if rule else None
    except (SQLAlchemyError, OSError) as exc:
        log.error(
            "upload_rule_read_failed",
            document_type=document_type,
            error_type=type(exc).__name__,
            duration_ms=_ms(started),
        )
        raise HTTPException(status_code=503, detail="Document settings are unavailable") from exc
    if type_uid is None:
        raise HTTPException(status_code=422, detail="Unknown document_type")
    if rule is None or version_uid is None:
        log.error("upload_rule_missing", document_type=document_type)
        raise HTTPException(status_code=503, detail=_NO_RULES)
    log.info(
        "upload_rule_read",
        document_type=document_type,
        version_no=rule.version_no,
        duration_ms=_ms(started),
    )
    return UploadRule(rule=rule, document_type_uid=type_uid, version_uid=version_uid)


async def current_upload_rules() -> list[DocumentRule]:
    """The published rule of every document type that has one (empty without a database)."""
    if not is_db_enabled():
        return []
    started = time.monotonic()
    try:
        async with get_sessionmaker()() as session:
            found = await load_document_rules(session)
    except (SQLAlchemyError, OSError) as exc:
        log.error(
            "upload_rules_read_failed", error_type=type(exc).__name__, duration_ms=_ms(started)
        )
        raise HTTPException(status_code=503, detail="Document settings are unavailable") from exc
    log.info("upload_rules_read", rule_count=len(found), duration_ms=_ms(started))
    return found


async def current_intake_settings(customer_type: str) -> WizardSettings | None:
    """The published intake pages of a customer type, or None when none were saved."""
    if not is_db_enabled():
        return None
    started = time.monotonic()
    try:
        async with get_sessionmaker()() as session:
            found = await load_wizard(session, customer_type)
    except (SQLAlchemyError, OSError) as exc:
        log.error(
            "intake_settings_read_failed",
            customer_type=customer_type,
            error_type=type(exc).__name__,
            duration_ms=_ms(started),
        )
        raise HTTPException(status_code=503, detail="Intake settings are unavailable") from exc
    log.info(
        "intake_settings_read",
        customer_type=customer_type,
        version_no=found.version_no if found else 0,
        saved=found is not None,
        duration_ms=_ms(started),
    )
    return found
