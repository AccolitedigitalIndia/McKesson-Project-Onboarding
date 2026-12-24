"""241226_3_CLEANUP_01 (retires the seeded test sign-in credentials) acts only in dev and qa.

No database needed: the revision is loaded from its file and ``retire`` is a spy.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pytest

_FILE = (
    Path(__file__).resolve().parents[1]
    / "migrations"
    / "versions"
    / "241226_3_CLEANUP_01_retire_seeded_test_sign_in_credentials.py"
)


def _load() -> Any:
    spec = importlib.util.spec_from_file_location("cleanup_01", _FILE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _no_db() -> type:
    return type("Op", (), {"get_bind": staticmethod(lambda: pytest.fail("touched the db"))})


def test_it_follows_the_previous_head() -> None:
    module = _load()
    assert (module.revision, module.down_revision) == ("241226_3_CLEANUP_01", "VIEW_0001")


@pytest.mark.parametrize("value", ["dev", "qa", " QA "])
def test_it_acts_in_dev_and_qa_even_with_seeding_off(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("ENVIRONMENT", value)
    monkeypatch.setenv("PWLOGIN_SEED", "off")
    module = _load()
    seen: list[Any] = []
    module.op = type("Op", (), {"get_bind": staticmethod(lambda: "conn")})
    module.retire = seen.append
    module.upgrade()
    assert seen == ["conn"]


@pytest.mark.parametrize("value", ["local", "prod", "production", "stage", "", "dev-qa", None])
def test_it_does_nothing_anywhere_else(monkeypatch: pytest.MonkeyPatch, value: str | None) -> None:
    if value is None:
        monkeypatch.delenv("ENVIRONMENT", raising=False)
    else:
        monkeypatch.setenv("ENVIRONMENT", value)
    module = _load()
    module.op = _no_db()
    module.upgrade()


@pytest.mark.parametrize("value", ["local", "dev", "qa", "prod"])
def test_the_downgrade_restores_nothing(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("ENVIRONMENT", value)
    module = _load()
    module.op = _no_db()
    module.downgrade()
