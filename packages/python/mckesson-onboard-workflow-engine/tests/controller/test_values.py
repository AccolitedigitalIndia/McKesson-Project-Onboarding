"""Step S07: the values it checks are planned one by one, not run as a step."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from tests.mini import mini
from workflow_engine.controller import evaluate
from workflow_engine.rules import NoRules
from workflow_engine.snapshot.parse import SnapshotError, parse_snapshot
from workflow_engine.state.models import OnboardingState

NOW = datetime(2026, 12, 2, 9, 0, tzinfo=UTC)


def check_action(**params: Any) -> dict[str, Any]:
    return {
        "position": 1,
        "fires_when": "on_start",
        "action_type": "call_adapter",
        "queue": None,
        "adapter_operation": "value_sources.check_value",
        "template": None,
        "audience": None,
        "params": params,
        "param_schema": None,
    }


def snapshot(**params: Any) -> Any:
    raw = mini()
    raw["data_fields"] += [
        {"field_key": "dea_number", "data_type": "text", "writer_role": "customer"}
    ]
    step = raw["steps"][1]
    step["scope"] = "value"
    step["actions"] = [check_action(**params)]
    return parse_snapshot(raw)


def state(**kw: Any) -> OnboardingState:
    base: dict[str, Any] = {
        "values": {"email": "a@b.test", "dea_number": "AB1234563"},
        "value_statuses": {"email": "pending", "dea_number": "pending"},
        "events_seen": frozenset({"e.start"}),
    }
    return OnboardingState(**{**base, **kw})


def checks(snap: Any, st: OnboardingState) -> list[Any]:
    decision = evaluate(snap, st, NOW, NoRules())
    return [a for a in decision.actions if a.target == "value_sources.check_value"]


def test_a_pending_value_of_a_listed_field_is_checked_once() -> None:
    planned = checks(snapshot(fields=["dea_number"]), state())
    assert len(planned) == 1
    assert planned[0].action_type == "call_adapter"
    assert planned[0].payload == {
        "operation": "value_sources.check_value",
        "inputs": {"field_key": "dea_number"},
    }


def test_the_payload_never_holds_the_value() -> None:
    (planned,) = checks(snapshot(fields=["dea_number"]), state())
    assert "AB1234563" not in str(planned.payload)
    assert "AB1234563" not in planned.idempotency_key


def test_a_field_that_is_not_listed_is_not_checked() -> None:
    planned = checks(snapshot(fields=["dea_number"]), state())
    assert [p.payload["inputs"]["field_key"] for p in planned] == ["dea_number"]


@pytest.mark.parametrize("status", ["passed", "discrepancy", "resolved"])
def test_a_value_that_was_checked_is_not_checked_again(status: str) -> None:
    st = state(value_statuses={"dea_number": status})
    assert checks(snapshot(fields=["dea_number"]), st) == []


def test_a_field_with_no_value_is_not_checked() -> None:
    st = state(values={"email": "a@b.test"}, value_statuses={"email": "pending"})
    assert checks(snapshot(fields=["dea_number"]), st) == []


def test_the_same_value_has_the_same_key_and_a_changed_one_a_new_key() -> None:
    snap = snapshot(fields=["dea_number"])
    (first,) = checks(snap, state())
    (again,) = checks(snap, state())
    (changed,) = checks(snap, state(values={"email": "a@b.test", "dea_number": "AB7654329"}))
    assert first.idempotency_key == again.idempotency_key
    assert first.idempotency_key != changed.idempotency_key


def test_a_disabled_step_checks_nothing() -> None:
    raw = mini()
    raw["data_fields"] += [
        {"field_key": "dea_number", "data_type": "text", "writer_role": "customer"}
    ]
    raw["steps"][1]["scope"] = "value"
    raw["steps"][1]["enabled"] = False
    raw["steps"][1]["actions"] = [check_action(fields=["dea_number"])]
    assert checks(parse_snapshot(raw), state()) == []


def test_the_step_itself_is_not_run() -> None:
    decision = evaluate(snapshot(fields=["dea_number"]), state(), NOW, NoRules())
    assert "S02" not in [c.code for c in decision.changes]


def test_a_field_that_is_not_a_data_field_is_refused_when_the_snapshot_is_read() -> None:
    with pytest.raises(SnapshotError):
        snapshot(fields=["not_a_field"])
