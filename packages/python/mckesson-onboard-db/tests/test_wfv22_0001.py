"""WFV22_0001 (external team roles, complete_tasks action): its shape, with no database."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any, cast

import pytest
from sqlalchemy import Table

_FILE = (
    Path(__file__).resolve().parents[1]
    / "migrations"
    / "versions"
    / "WFV22_0001_team_roles_and_actions.py"
)


def _load() -> Any:
    spec = importlib.util.spec_from_file_location("wfv22_0001", _FILE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_chain() -> None:
    module = _load()
    assert module.revision == "WFV22_0001" and module.down_revision == "PWLOGIN_0004"


def test_the_action_check_keeps_every_earlier_value_and_adds_complete_tasks() -> None:
    from mckesson_db.workflow_constants import EventActionType

    module = _load()
    new = {v.strip().strip("'") for v in module._NEW.split(",")}
    # WFE_0011 (the start event's gate) comes after this revision and adds check_start_event
    assert new == {a.value for a in EventActionType} - {"check_start_event"}
    assert set(module._OLD.split(", ")) < set(module._NEW.split(", "))


@pytest.mark.parametrize("name", ["external.licensing_compliance", "external.accounts_payable"])
def test_the_team_roles_are_listed(name: str) -> None:
    assert name in _load()._ROLES


def test_the_model_has_the_one_type_match_check() -> None:
    from mckesson_db.models import UserGroup

    names = {c.name for c in cast(Table, UserGroup.__table__).constraints if c.name}
    assert "user_group_type_role_match_ck" in names
    assert "user_group_type_ck" not in names and "user_group_role_type_ck" not in names
