"""CLOCK_0001 and OPPEDIT_0001 (MPL-1067): the chain and what they add (no database)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from typing import Any

VERSIONS = Path(__file__).resolve().parents[1] / "migrations" / "versions"


def _load(name: str) -> Any:
    path = next(p for d in (VERSIONS, VERSIONS.parent / "archive") for p in d.glob(f"{name}_*.py"))
    spec = importlib.util.spec_from_file_location(name.lower(), path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_two_revisions_follow_the_case_door_permissions_in_one_line() -> None:
    clock, edit = _load("CLOCK_0001"), _load("OPPEDIT_0001")
    assert clock.down_revision == "OSET_0001"
    assert edit.down_revision == "MK203_0001"


def test_the_clock_has_the_four_milestones_the_runner_records() -> None:
    # app/repository/step1_clock.py records these keys; a rename on one side breaks the other
    clock = _load("CLOCK_0001")
    assert clock._CLOCK == "step1_time"
    assert [key for key, _ in clock._MILESTONES] == [
        "step1_started",
        "step1_paused",
        "step1_resumed",
        "step1_released",
        "step1_cancelled",
    ]


def test_the_edit_event_records_values_from_sales() -> None:
    edit = _load("OPPEDIT_0001")
    assert edit._EVENT == "salesforce.opportunity.edited"
    params = json.loads(edit._PARAMS)
    assert params["source"] == "sales"
    # only the opportunity's own fields: never a lookup result, a flag, a SAP number or the email
    assert set(params["fields"]) == {
        "specialty",
        "est_drug_spend",
        "services",
        "location_count",
        "existing_customer",
        "legal_name",
        "address",
    }
