"""PWLOGIN_0002 (the dev/QA users) acts only in dev and qa, and checks its entries.

No database needed: the revision is loaded from its file and ``provision`` is replaced by a spy.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

_FILE = Path(__file__).resolve().parents[1] / "migrations" / "versions" / "PWLOGIN_0002_users.py"
_HASH = "$argon2id$v=19$m=65536,t=3,p=4$c2FsdA$aGFzaA"


class _Conn(str):
    """A stand-in connection: equal to "conn", and it answers the host of its URL (a local one)."""

    engine = SimpleNamespace(url=SimpleNamespace(host="localhost", query={}))


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("pwlogin_0002", _FILE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _entry(**change: Any) -> dict[str, Any]:
    entry = {
        "email": "a@example.com",
        "display_name": "A",
        "user_type": "internal",
        "tenant_code": "PS",
        "role": "portal.admin",
        "dob_hash": _HASH,
        "question_1": "q1?",
        "answer_1_hash": _HASH,
        "question_2": "q2?",
        "answer_2_hash": _HASH,
    }
    entry.update(change)
    return entry


@pytest.mark.parametrize("value", ["local", "dev", "qa", " DEV "])
def test_it_provisions_in_dev_and_qa(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    monkeypatch.setenv("ENVIRONMENT", value)
    module: Any = _load()
    seen: list[Any] = []
    module.op = type("Op", (), {"get_bind": staticmethod(lambda: _Conn("conn"))})
    module.provision = lambda bind, users: seen.append((bind, users))
    module.grant_portal_admin_permissions = lambda bind: seen.append(("grant", bind))
    module.upgrade()
    assert seen == [("conn", module.USERS), ("grant", "conn")]


@pytest.mark.parametrize("value", ["prod", "stage", "", "dev-qa"])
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


@pytest.mark.parametrize("value", ["local", "dev", "qa"])
def test_the_downgrade_revokes_the_grant_in_dev_and_qa(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    monkeypatch.setenv("ENVIRONMENT", value)
    module: Any = _load()
    seen: list[Any] = []
    module.op = type("Op", (), {"get_bind": staticmethod(lambda: _Conn("conn"))})
    module.revoke_portal_admin_permissions = lambda bind: seen.append(bind)
    module.downgrade()
    assert seen == ["conn"]


def test_the_revision_chains_after_the_password_table() -> None:
    module: Any = _load()
    assert module.revision == "PWLOGIN_0002" and module.down_revision == "PWLOGIN_0001"
    assert module.ALLOWED_ENVIRONMENTS == ("local", "dev", "qa")


def test_the_frozen_admin_permissions_equal_the_matrix() -> None:
    from mckesson_db.permission_matrix import ROLES

    module: Any = _load()
    assert set(module.PORTAL_ADMIN_PERMISSIONS) == set(ROLES["portal.admin"])
    assert len(module.PORTAL_ADMIN_PERMISSIONS) == len(set(module.PORTAL_ADMIN_PERMISSIONS))


def test_the_listed_people_hold_only_hashes_and_one_is_a_portal_admin() -> None:
    # Only argon2id hashes may be committed, never a plain date of birth or answer.
    module: Any = _load()
    assert module.USERS, "the first administrator must be listed"
    for entry in module.USERS:
        for key in ("dob_hash", "answer_1_hash", "answer_2_hash"):
            assert str(entry[key]).startswith("$argon2id$"), key
    assert any(e.get("role") == "portal.admin" for e in module.USERS)


def test_a_good_entry_passes_and_the_shipped_list_is_valid() -> None:
    module: Any = _load()
    module.check_entry(_entry())
    module.check_entry(_entry(user_type="external", role=None))
    for entry in module.USERS:
        module.check_entry(entry)


@pytest.mark.parametrize(
    "change",
    [
        {"email": ""},
        {"user_type": "other"},
        {"role": None},  # staff without a role
        {"dob_hash": "1990-04-02"},  # a plain date, not a hash
        {"answer_1_hash": "rex"},
        {"answer_2_hash": ""},
        {"question_1": " "},
    ],
)
def test_an_unusable_entry_is_refused_without_quoting_it(change: dict[str, Any]) -> None:
    module: Any = _load()
    with pytest.raises(ValueError) as e:
        module.check_entry(_entry(**change))
    assert "a@example.com" not in str(e.value) and "1990" not in str(e.value)
