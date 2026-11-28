"""The structure of the service: every module exists and imports. Some modules are still empty."""

from __future__ import annotations

import importlib

import pytest

MODULES = [
    "app",
    "app.main",
    "app.config",
    "app.db",
    "app.deps",
    "app.errors",
    "app.schemas",
    "app.tenant_code",
    "app.repository",
    "app.repository.intake",
    "app.repository.snapshots",
    "app.repository.state",
    "app.repository.view",
    "app.repository.writes",
    "app.runtime",
    "app.channels",
    "app.runtime.claim",
    "app.runtime.inbox_signal",
    "app.runtime.intake",
    "app.runtime.prerequisites",
    "app.runtime.actions",
    "app.runtime.actions.base",
    "app.runtime.actions.factory",
    "app.runtime.actions.tenant",
    "app.runtime.actions.onboarding",
    "app.runtime.actions.records",
    "app.runtime.inbox",
    "app.runtime.evaluation",
    "app.runtime.timers",
    "app.runtime.sweep",
    "app.executor",
    "app.executor.outbox",
    "app.executor.dispatch",
    "app.routes",
    "app.routes.health",
    "app.routes.events",
    "app.testui",
    "app.testui.expected",
    "app.testui.routes",
    "app.testui.schemas",
    "app.testui.service",
]


@pytest.mark.parametrize("module", MODULES)
def test_module_imports(module: str) -> None:
    importlib.import_module(module)
