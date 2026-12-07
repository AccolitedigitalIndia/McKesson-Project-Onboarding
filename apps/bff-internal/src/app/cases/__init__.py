"""Command Center case data: the `CaseSource` seam, its mock, and the per-role queue rules.

`CASE_SOURCE` picks the source. Only `mock` exists today and it is allowed only in
ENVIRONMENT=local|development|dev, where it is also the default. Elsewhere, with no real source
configured yet, the queue routes answer 503 instead of showing made-up customers.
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
from onboard_logging import get_logger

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


def _mock() -> CaseSource:
    from app.cases.mock_source import MockCaseSource

    return MockCaseSource()


# CASE_SOURCE value -> how to build that source. A real source (the case/workflow service, the
# Salesforce sync) is one entry here plus a class that implements `CaseSource`; routes, role
# rules and the web app do not change. See README.md in this folder.
SOURCES: dict[str, Callable[[], CaseSource]] = {"mock": _mock}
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
