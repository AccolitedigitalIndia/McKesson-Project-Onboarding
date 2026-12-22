"""ASSIGN_0001 (Team Lead and Specialist for PS and SES) lists what it should and reuses the
PWLOGIN_0004 gate. No database needed."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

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
