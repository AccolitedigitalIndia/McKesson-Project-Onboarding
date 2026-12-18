"""Run the real TASK_0004 seed (default task types and case views) on a test connection.

The migration is the only place that holds this SQL; a test that needs the defaults runs it here
rather than a second copy of it. It seeds only where ``APPLY_WORKFLOW_RELEASES`` is true, so the
flag is set for the call.
"""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
from types import ModuleType

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import Connection
from sqlalchemy.ext.asyncio import AsyncConnection

_PATH = (
    Path(__file__).resolve().parents[3]
    / "packages"
    / "python"
    / "mckesson-onboard-db"
    / "migrations"
    / "versions"
    / "TASK_0004_case_view_defaults.py"
)


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("task_0004_seed", _PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _run(sync_connection: Connection) -> None:
    module = _load()
    with Operations.context(MigrationContext.configure(sync_connection)):
        module.upgrade()


async def seed_defaults(db: AsyncConnection) -> None:
    """Seed the default task types and case views (a second call changes nothing)."""
    before = os.environ.get("APPLY_WORKFLOW_RELEASES")
    os.environ["APPLY_WORKFLOW_RELEASES"] = "true"
    try:
        await db.run_sync(_run)
    finally:
        if before is None:
            os.environ.pop("APPLY_WORKFLOW_RELEASES", None)
        else:
            os.environ["APPLY_WORKFLOW_RELEASES"] = before
