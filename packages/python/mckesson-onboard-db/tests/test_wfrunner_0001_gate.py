"""WFRUNNER_0001 (the system.wf_runner role) acts only in dev and qa. No database needed."""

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
    / "WFRUNNER_0001_wf_runner_role.py"
)


class _Conn(str):
    """A stand-in connection: equal to "conn", and it answers the host of its URL (a local one)."""

    engine = SimpleNamespace(url=SimpleNamespace(host="localhost", query={}))


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("wfrunner_0001", _FILE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("value", ["local", "dev", "qa", " QA "])
def test_it_creates_the_role_in_dev_and_qa(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("ENVIRONMENT", value)
    module: Any = _load()
    seen: list[Any] = []
    module.op = type("Op", (), {"get_bind": staticmethod(lambda: _Conn("conn"))})
    module.create_role = lambda bind: seen.append(bind)
    module.upgrade()
    assert seen == ["conn"]


def test_the_test_only_switch_skips_the_role(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "dev")
    monkeypatch.setenv("PWLOGIN_SEED", "off")
    module: Any = _load()
    module.op = type("Op", (), {"get_bind": staticmethod(lambda: pytest.fail("touched the db"))})
    module.upgrade()


@pytest.mark.parametrize("value", ["prod", "production", "stage", "", "dev-qa"])
def test_it_does_nothing_anywhere_else(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("ENVIRONMENT", value)
    module: Any = _load()
    module.op = type("Op", (), {"get_bind": staticmethod(lambda: pytest.fail("touched the db"))})
    module.upgrade()
    module.downgrade()


def test_it_does_nothing_when_environment_is_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    module: Any = _load()
    module.op = type("Op", (), {"get_bind": staticmethod(lambda: pytest.fail("touched the db"))})
    module.upgrade()
    module.downgrade()


@pytest.mark.parametrize("value", ["local", "dev", "qa"])
def test_the_downgrade_removes_the_role_in_dev_and_qa(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("ENVIRONMENT", value)
    module: Any = _load()
    seen: list[Any] = []
    module.op = type("Op", (), {"get_bind": staticmethod(lambda: _Conn("conn"))})
    module.remove_role = lambda bind: seen.append(bind)
    module.downgrade()
    assert seen == ["conn"]


def test_the_revision_chains_after_the_current_head_and_is_dev_qa_only() -> None:
    module: Any = _load()
    assert module.revision == "WFRUNNER_0001" and module.down_revision == "WFE_0009"
    assert module.ALLOWED_ENVIRONMENTS == ("local", "dev", "qa")
    assert module.ROLE == "system.wf_runner" and module.ROLE_TYPE == "internal"
    assert module.PERMISSION == "wf_runner.access"
