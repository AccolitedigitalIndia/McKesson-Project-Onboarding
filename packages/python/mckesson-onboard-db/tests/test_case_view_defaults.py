"""The frozen copy of the default case views in TASK_0004 equals ``case_view_defaults``."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

from mckesson_db import case_view_defaults as defaults

_PATH = (
    Path(__file__).resolve().parents[1]
    / "migrations"
    / "versions"
    / "TASK_0004_case_view_defaults.py"
)


def _migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("task_0004", _PATH)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_migration_holds_the_same_defaults() -> None:
    m = _migration()
    assert m._NAMES == defaults.DEPARTMENT_NAMES
    assert m._FIELDS == defaults.FIELDS
    assert m._HEADER == '["' + '", "'.join(defaults.HEADER_FIELDS) + '"]'
    assert m._SYS == defaults.SYSTEM_UID


def test_the_migration_holds_the_same_task_types() -> None:
    m = _migration()
    assert m._TYPES == defaults.TASK_TYPES
    assert m._REPEAT_MINUTES == defaults.REPEAT_MINUTES
