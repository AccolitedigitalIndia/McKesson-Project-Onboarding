"""PWLOGIN_0001 acts only in dev and qa: anywhere else (unset included) it does nothing.

No database needed: the revision is loaded from its file and its ``op`` is replaced by a recorder.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

_FILE = (
    Path(__file__).resolve().parents[1]
    / "migrations"
    / "versions"
    / "PWLOGIN_0001_user_credential.py"
)


class _Conn(str):
    """A stand-in connection: equal to "conn", and it answers the host of its URL (a local one)."""

    engine = SimpleNamespace(url=SimpleNamespace(host="localhost", query={}))


class _Recorder:
    def __init__(self) -> None:
        self.statements: list[str] = []

    def execute(self, statement: str) -> None:
        self.statements.append(statement)

    def get_bind(self) -> _Conn:
        return _Conn("conn")


def _load(recorder: _Recorder) -> ModuleType:
    spec = importlib.util.spec_from_file_location("pwlogin_0001", _FILE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.op = recorder  # type: ignore[attr-defined]
    return module


@pytest.mark.parametrize("value", ["local", "dev", "qa", "DEV", " Qa ", "dev "])
def test_it_acts_in_dev_and_qa(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("ENVIRONMENT", value)
    recorder = _Recorder()
    module = _load(recorder)
    module.upgrade()
    assert any("CREATE TABLE onboard.user_credential" in s for s in recorder.statements)
    recorder.statements.clear()
    module.downgrade()
    assert recorder.statements == ["DROP TABLE IF EXISTS onboard.user_credential"]


@pytest.mark.parametrize(
    "value", ["prod", "production", "stage", "staging", "development", "", "dev-qa", "qa2"]
)
def test_it_does_nothing_anywhere_else(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("ENVIRONMENT", value)
    recorder = _Recorder()
    module = _load(recorder)
    module.upgrade()
    module.downgrade()
    assert recorder.statements == []


def test_it_does_nothing_when_environment_is_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    recorder = _Recorder()
    module = _load(recorder)
    module.upgrade()
    module.downgrade()
    assert recorder.statements == []


def test_the_revision_chains_after_the_current_one_and_is_gated_in_one_place() -> None:
    module: Any = _load(_Recorder())
    assert module.revision == "PWLOGIN_0001"
    assert module.down_revision == "RULE_0001"
    assert module.ALLOWED_ENVIRONMENTS == ("local", "dev", "qa")
