"""The structure of the service: every module exists and imports. The modules are empty for now."""

from __future__ import annotations

import importlib

import pytest

MODULES = [
    "app",
    "app.main",
    "app.config",
    "app.repository",
    "app.repository.snapshots",
    "app.repository.state",
    "app.repository.writes",
    "app.runtime",
    "app.runtime.inbox",
    "app.runtime.evaluation",
    "app.runtime.timers",
    "app.runtime.sweep",
    "app.executor",
    "app.executor.outbox",
    "app.executor.dispatch",
    "app.routes",
    "app.routes.health",
]


@pytest.mark.parametrize("module", MODULES)
def test_module_imports(module: str) -> None:
    importlib.import_module(module)
