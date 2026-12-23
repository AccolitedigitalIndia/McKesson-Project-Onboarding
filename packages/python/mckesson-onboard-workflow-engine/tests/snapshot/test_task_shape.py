"""The ``task`` payload of a create_task action (snapshot/task_shape.py)."""

from __future__ import annotations

from typing import Any

from workflow_engine.actions import params_problems
from workflow_engine.snapshot.models import Action
from workflow_engine.snapshot.task_shape import expand_task_params, source_from_text

TASK: dict[str, Any] = {
    "title": "Mandatory fields are missing: correct them, or override with a reason",
    "role": "bd.sales_ae",
    "user_type": "internal",
    "raised_when": {"fact": "mandatory_fields_missing"},
    "context_shown": {"Customer": "case.tenant_name", "Opportunity": "case.opportunity_id"},
    "mandatory_fields_fact": "mandatory_fields_present = five fields are all present",
}


def _action(params: dict[str, Any]) -> Action:
    return Action(position=1, fires_when="on_event", action_type="create_task", params=params)


def test_the_task_object_is_read_as_the_keys_the_engine_knows() -> None:
    params = _action({"task": TASK}).params
    assert params["title"] == TASK["title"]
    assert (params["role"], params["user_type"]) == ("bd.sales_ae", "internal")
    assert params["when"] == {"fact": "mandatory_fields_missing"}
    assert params["context"] == {
        "Customer": {"case": "tenant_name"},
        "Opportunity": {"case": "opportunity_id"},
    }
    assert params["task"] == TASK  # the shape the configuration holds stays visible


def test_a_task_in_the_new_shape_has_no_problems_and_the_old_shape_still_works() -> None:
    assert params_problems(_action({"task": TASK}), set()) == []
    old = {
        "title": "T",
        "role": "bd.sales_ae",
        "user_type": "internal",
        "when": {"fact": "x"},
        "context": {"Customer": {"case": "tenant_name"}},
    }
    assert params_problems(_action(old), set()) == []
    assert expand_task_params(old) == old


def test_source_text_covers_every_kind_a_task_shows() -> None:
    assert source_from_text("case.tenant_name") == {"case": "tenant_name"}
    assert source_from_text("field.legal_name") == {"field": "legal_name"}
    assert source_from_text("identifier.npi") == {"identifier": "npi"}
    assert source_from_text("optional.npi_result") == {"optional": "npi_result"}
    assert source_from_text("missing.legal_name, address") == {"missing": ["legal_name", "address"]}
    assert source_from_text("not a source") == "not a source"


def test_mistakes_in_the_task_object_are_reported() -> None:
    unknown = params_problems(_action({"task": {**TASK, "bogus": 1}}), set())
    assert "task: unknown key 'bogus'" in unknown
    bad_source = {**TASK, "context_shown": {"X": "nonsense"}}
    assert any("not a source" in p for p in params_problems(_action({"task": bad_source}), set()))
    clash = params_problems(_action({"task": TASK, "title": "Another"}), set())
    assert any("differs next to it" in p for p in clash)
    no_role = {k: v for k, v in TASK.items() if k != "role"}
    assert any("needs both" in p for p in params_problems(_action({"task": no_role}), set()))
