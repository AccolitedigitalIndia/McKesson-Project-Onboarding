"""Command Center case data: the `CaseSource` seam, its mock, and the per-role queue rules.

`CASE_SOURCE` picks the source: `mock` (made-up data, allowed only in
ENVIRONMENT=local|development|dev, where it is the default) or `db` (the portal database; needs
DATABASE_URL, checked at start-up). With no source configured, the queue routes answer 503 instead
of showing made-up customers.
"""

from __future__ import annotations

import os
from collections.abc import Callable

from app.cases.notifications import NotificationReadStore
from app.cases.source import (
    CaseActionRefusedError,
    CaseNotFoundError,
    CaseSource,
    StaffNotFoundError,
)
from auth_core.session_login import ConfigError
from fastapi import HTTPException
from mckesson_logging import get_logger

log = get_logger(__name__)

__all__ = [
    "CaseActionRefusedError",
    "CaseNotFoundError",
    "CaseSource",
    "StaffNotFoundError",
    "get_case_source",
    "get_notification_reads",
    "load_case_source",
]


def _persona_fallback() -> bool:
    """Whether a signed-in person who is not in the mock fixture acts as their role's persona.

    On in ENVIRONMENT=local (the mock sign-in's people are not all in the fixture). In a deployed
    environment a real person would otherwise act as a made-up colleague, so there it is off
    unless CASE_MOCK_PERSONAS=true says so; off, they get 403 `no_staff_record`."""
    explicit = (os.getenv("CASE_MOCK_PERSONAS") or "").strip().lower()
    if explicit:
        return explicit in {"1", "true", "yes"}
    return (os.getenv("ENVIRONMENT") or "").strip().lower() == "local"


def _mock() -> CaseSource:
    from app.cases.mock_source import MockCaseSource

    fallback = _persona_fallback()
    log.info("mock_case_personas", enabled=fallback)
    return MockCaseSource(persona_fallback=fallback)


# CASE_SOURCE value -> how to build that source. A real source (the case/workflow service, the
# Salesforce sync) is one entry here plus a class that implements `CaseSource`; routes, role
# rules and the web app do not change. See README.md in this folder.
def _db() -> CaseSource:
    from app.cases.db_source import DbCaseSource
    from app.db.engine import is_db_enabled

    if not is_db_enabled():
        raise ConfigError("CASE_SOURCE=db needs DATABASE_URL: the cases are read from the database")
    log.info("db_case_source_selected")
    return DbCaseSource()


SOURCES: dict[str, Callable[[], CaseSource]] = {"mock": _mock, "db": _db}
# Sources that hold made-up data: allowed, and the default, only in local and dev.
LOCAL_ONLY = frozenset({"mock"})
DEFAULT_LOCAL = "mock"
# The environments those sources are allowed in. This is this module's own list: the shared
# `is_development_env` means "local" only (it gates sign-in shortcuts), and the mock cases are
# also meant for the deployed dev environment.
MOCK_ENVIRONMENTS = frozenset({"local", "development", "dev"})


def _mock_allowed() -> bool:
    """An unset ENVIRONMENT counts as production, as everywhere else."""
    return (os.getenv("ENVIRONMENT") or "").strip().lower() in MOCK_ENVIRONMENTS


_source: CaseSource | None = None
_loaded = False
_reads = NotificationReadStore()


def _configured_name() -> str | None:
    raw = (os.getenv("CASE_SOURCE") or "").strip().lower()
    if not raw:
        return DEFAULT_LOCAL if _mock_allowed() else None
    if raw not in SOURCES:
        raise ConfigError(f"CASE_SOURCE '{raw}' is not one of: {', '.join(sorted(SOURCES))}")
    if raw in LOCAL_ONLY and not _mock_allowed():
        raise ConfigError(f"CASE_SOURCE={raw} is only allowed in ENVIRONMENT=local|development|dev")
    return raw


def load_case_source() -> CaseSource | None:
    """Build the configured source once (start-up). A bad CASE_SOURCE stops the start-up."""
    global _source, _loaded
    if _loaded:
        return _source
    name = _configured_name()
    _source = SOURCES[name]() if name else None
    _loaded = True
    log.info("case_source_selected", source=name or "none")
    return _source


def reset_case_source() -> None:
    """Tests: forget the source (and the read notifications) so the next request reloads."""
    global _source, _loaded, _reads
    _source, _loaded = None, False
    _reads = NotificationReadStore()


def get_case_source() -> CaseSource:
    """Dependency: the case source, or 503 when none is configured."""
    source = load_case_source()
    if source is None:
        log.error("case_source_not_configured")
        raise HTTPException(status_code=503, detail="Case data is not configured")
    return source


def get_notification_reads() -> NotificationReadStore:
    return _reads
