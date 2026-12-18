"""Reads the saved intake and document upload settings (MK2-03-02).

The settings live in the ``config`` schema and an administrator saves them through the Workflow
Runner's configurator (``mckesson_db.portal_settings`` is the one place that reads and writes the
tables). This module is the customer API's read side.

* No database configured (local, in-memory mode): there are no saved settings. The upload rules are
  the built-in ones (``DEFAULT_UPLOAD_SETTINGS``, the values that used to be written in code) and
  there are no intake settings.
* A database is configured but the read fails: 503. A store error never turns into a silent
  fallback, because a customer would then be checked against rules nobody chose.
"""

from __future__ import annotations

import time

from app.db.engine import get_sessionmaker, is_db_enabled
from fastapi import HTTPException
from mckesson_db.portal_settings import (
    DEFAULT_UPLOAD_SETTINGS,
    IntakeSettings,
    UploadSettings,
    load_intake_settings,
    load_upload_settings,
)
from mckesson_logging import get_logger
from sqlalchemy.exc import SQLAlchemyError

log = get_logger(__name__)


def _ms(started: float) -> int:
    return round((time.monotonic() - started) * 1000)


async def current_upload_settings() -> UploadSettings:
    """The rules an upload is checked against: the saved ones, else the built-in ones."""
    if not is_db_enabled():
        return DEFAULT_UPLOAD_SETTINGS
    started = time.monotonic()
    try:
        async with get_sessionmaker()() as session:
            found = await load_upload_settings(session)
    except (SQLAlchemyError, OSError) as exc:
        log.error(
            "upload_settings_read_failed",
            error_type=type(exc).__name__,
            duration_ms=_ms(started),
        )
        raise HTTPException(status_code=503, detail="Document settings are unavailable") from exc
    log.info(
        "upload_settings_read",
        version_no=found.version_no if found else 0,
        saved=found is not None,
        duration_ms=_ms(started),
    )
    return found or DEFAULT_UPLOAD_SETTINGS


async def current_intake_settings(customer_type: str) -> IntakeSettings | None:
    """The saved intake settings of a customer type, or None when none were saved."""
    if not is_db_enabled():
        return None
    started = time.monotonic()
    try:
        async with get_sessionmaker()() as session:
            found = await load_intake_settings(session, customer_type)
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
