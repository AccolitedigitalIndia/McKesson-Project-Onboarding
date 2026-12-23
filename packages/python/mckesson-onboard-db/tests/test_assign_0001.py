"""ASSIGN_0001 (Team Lead and Specialist for PS and SES) lists what it should and reuses the
PWLOGIN_0004 gate. No database needed."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

_FILE = (
    Path(__file__).resolve().parents[1]
    / "migrations"
    / "versions"
    / "ASSIGN_0001_ps_ses_test_leads_and_specialists.py"
)


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("assign_0001", _FILE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_it_follows_vis_0001() -> None:
    module = _load()
    assert (module.revision, module.down_revision) == ("ASSIGN_0001", "VIS_0001")


def test_one_lead_and_one_specialist_for_each_of_ps_and_ses() -> None:
    users = _load().USERS
    assert {(role, tenant) for _, _, role, tenant in users} == {
        ("onboarding.team_lead", "PS"),
        ("onboarding.specialist", "PS"),
        ("onboarding.team_lead", "SES"),
        ("onboarding.specialist", "SES"),
    }
    assert len({email for email, *_ in users}) == 4


def test_it_does_nothing_in_production_or_without_an_environment() -> None:
    base = _load()._pwlogin()
    assert not base.runs_here({"ENVIRONMENT": "production"})
    assert not base.runs_here({})
    assert base.runs_here({"ENVIRONMENT": "qa"})


class _Base:
    """A stand-in for PWLOGIN_0004: records what the revision asks of it."""

    PASSWORD_HASH = "hash"  # noqa: S105  (a fixture value, not a secret)

    def __init__(self, runs: bool) -> None:
        self.runs = runs
        self.calls: list[tuple[str, object]] = []

    def _host_if_local(self) -> None:
        return None

    def runs_here(self, env: object = None, host: object = None) -> bool:
        return self.runs

    def provision(self, bind: object, users: object, password_hash: str) -> int:
        self.calls.append(("provision", users))
        return len(users)  # type: ignore[arg-type]

    def remove(self, bind: object, users: object, password_hash: str) -> None:
        self.calls.append(("remove", users))


def _with_base(monkeypatch: pytest.MonkeyPatch, runs: bool) -> tuple[ModuleType, _Base]:
    module, base = _load(), _Base(runs)
    monkeypatch.setattr(module, "_pwlogin", lambda: base)
    monkeypatch.setattr(module, "op", SimpleNamespace(get_bind=lambda: object()))
    monkeypatch.delenv("PWLOGIN_SEED", raising=False)
    return module, base


def test_upgrade_and_downgrade_do_nothing_where_the_gate_is_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module, base = _with_base(monkeypatch, runs=False)
    module.upgrade()
    module.downgrade()
    assert base.calls == []


def test_upgrade_provisions_and_downgrade_removes_the_four_users(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    module, base = _with_base(monkeypatch, runs=True)
    module.upgrade()
    module.downgrade()
    assert base.calls == [("provision", module.USERS), ("remove", module.USERS)]


def test_upgrade_honours_pwlogin_seed_off(monkeypatch: pytest.MonkeyPatch) -> None:
    module, base = _with_base(monkeypatch, runs=True)
    monkeypatch.setenv("PWLOGIN_SEED", "off")
    module.upgrade()
    assert base.calls == []
