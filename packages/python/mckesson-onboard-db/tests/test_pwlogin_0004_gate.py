"""PWLOGIN_0004 (one test user per staff role) acts only in dev and qa, and lists what it should.

No database needed: the revision is loaded from its file and ``provision``/``remove`` are spies.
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
    / "PWLOGIN_0004_role_test_users.py"
)


class _Conn(str):
    """A stand-in connection: equal to "conn", and it answers the host of its URL (a local one)."""

    engine = SimpleNamespace(url=SimpleNamespace(host="localhost", query={}))


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("pwlogin_0004", _FILE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _no_db() -> type:
    return type("Op", (), {"get_bind": staticmethod(lambda: pytest.fail("touched the db"))})


@pytest.mark.parametrize("value", ["local", "dev", "qa", " DEV "])
def test_it_provisions_in_dev_and_qa(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("ENVIRONMENT", value)
    monkeypatch.delenv("PWLOGIN_SEED", raising=False)
    module: Any = _load()
    seen: list[Any] = []
    module.op = type("Op", (), {"get_bind": staticmethod(lambda: _Conn("conn"))})

    def spy(bind: Any, users: Any, password_hash: str) -> int:
        seen.append((bind, users, password_hash))
        return len(users)

    module.provision = spy
    module.upgrade()
    assert seen == [("conn", module.USERS, module.PASSWORD_HASH)]


@pytest.mark.parametrize("value", ["prod", "production", "stage", "", "dev-qa"])
def test_it_does_nothing_anywhere_else(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("ENVIRONMENT", value)
    module: Any = _load()
    module.op = _no_db()
    module.upgrade()
    module.downgrade()


def test_it_does_nothing_when_environment_is_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    module: Any = _load()
    module.op = _no_db()
    module.upgrade()
    module.downgrade()


def test_seed_off_skips_even_in_dev(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "dev")
    monkeypatch.setenv("PWLOGIN_SEED", "off")
    module: Any = _load()
    module.op = _no_db()
    module.upgrade()


@pytest.mark.parametrize("value", ["local", "dev", "qa"])
def test_the_downgrade_removes_the_users_in_dev_and_qa(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("ENVIRONMENT", value)
    module: Any = _load()
    seen: list[Any] = []
    module.op = type("Op", (), {"get_bind": staticmethod(lambda: _Conn("conn"))})
    module.remove = lambda bind, users, h: seen.append((bind, users, h))
    module.downgrade()
    assert seen == [("conn", module.USERS, module.PASSWORD_HASH)]


def test_the_list_is_the_staff_roles_with_unique_emails() -> None:
    module: Any = _load()
    emails = [u[0] for u in module.USERS]
    roles = [u[2] for u in module.USERS]
    assert len(set(emails)) == len(emails) == 14
    assert len(set(roles)) == len(roles)
    assert all(e.startswith("mckesson_") and e.endswith("@mck.com") for e in emails)
    assert not {"primary", "secondary"} & set(roles)
    assert module.PASSWORD_HASH.startswith("$argon2id$")
