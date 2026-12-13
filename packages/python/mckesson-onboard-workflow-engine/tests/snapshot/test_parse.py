"""parse_snapshot: strict, and it refuses a snapshot that does not hold together."""

from __future__ import annotations

import json
from typing import Any

import pytest

from tests.mini import fact, mini, step
from workflow_engine.snapshot.parse import SnapshotError, parse_snapshot


def test_a_good_snapshot_parses_from_a_dict_or_from_json() -> None:
    from_dict = parse_snapshot(mini())
    assert from_dict.workflow_key == "mini" and [s.code for s in from_dict.steps][:2] == [
        "S01",
        "S02",
    ]
    assert parse_snapshot(json.dumps(mini())) == from_dict
    assert parse_snapshot(json.dumps(mini()).encode()) == from_dict
    assert from_dict.fact("exists").expression == {"case_exists": True}
    assert from_dict.step("S03").dependencies[0].label == "Ready to launch"
    assert from_dict.field_type("email") == "text" and from_dict.field_type("nope") is None


def test_the_models_are_frozen() -> None:
    snapshot = parse_snapshot(mini())
    with pytest.raises(ValueError):
        snapshot.workflow_key = "other"  # type: ignore[misc]


def problems_of(raw: Any) -> list[str]:
    with pytest.raises(SnapshotError) as caught:
        parse_snapshot(raw)
    return caught.value.problems


def test_an_unknown_field_is_refused_at_every_level() -> None:
    top = mini()
    top["surprise"] = 1
    assert problems_of(top) == ["surprise: not valid"]
    nested = mini()
    nested["steps"][0]["surprise"] = 1
    assert problems_of(nested) == ["steps.0.surprise: not valid"]


def test_a_missing_or_mistyped_field_is_refused() -> None:
    raw = mini()
    del raw["facts"]
    raw["version_no"] = "one"
    assert problems_of(raw) == ["facts: not valid", "version_no: not valid"]


def test_something_that_is_not_json_is_refused() -> None:
    assert problems_of("{not json") == ["not JSON"]


def test_duplicate_keys_and_codes_are_refused() -> None:
    raw = mini()
    raw["facts"].append(fact("exists", {"case_exists": True}))
    raw["steps"].append(raw["steps"][0])
    assert problems_of(raw) == ["duplicate fact key exists", "duplicate step code S01"]


def test_a_fact_or_step_or_rule_that_is_named_must_exist() -> None:
    raw = mini()
    raw["facts"].append(
        fact("bad", {"all": [{"fact": "nothing"}, {"step_done": "S99"}, {"rule_satisfied": "r9"}]})
    )
    found = problems_of(raw)
    assert found == ["fact bad: no fact nothing", "fact bad: no step S99", "fact bad: no rule r9"]


def test_a_step_dependency_and_done_when_are_checked_too() -> None:
    raw = mini()
    raw["steps"].append(step("S05", "Bad", [("dep", {"fact": "nothing"})], {"step_done": "S99"}))
    found = problems_of(raw)
    assert "S05 done_when: no step S99" in found
    assert "S05 dependency 'dep': no fact nothing" in found


@pytest.mark.parametrize(
    "expr",
    [
        {},
        {"a": 1, "b": 2},
        {"all": []},
        {"all": [{"bogus": 1}]},
        {"decision_is": {"kind": "k"}},
        {"case_exists": False},
        {"value_present": ""},
        {"fact": 3},
    ],
)
def test_an_expression_of_a_shape_that_is_not_known_is_refused(expr: dict[str, Any]) -> None:
    raw = mini()
    raw["facts"].append(fact("bad", expr))
    assert any(p.startswith("fact bad:") for p in problems_of(raw))


def test_facts_that_depend_on_themselves_are_refused() -> None:
    raw = mini()
    raw["facts"].append(fact("a", {"fact": "b"}))
    raw["facts"].append(fact("b", {"all": [{"fact": "a"}]}))
    found = problems_of(raw)
    assert any("facts depend on themselves" in p and "a -> b -> a" in p for p in found)
    own = mini()
    own["facts"].append(fact("self", {"not": {"fact": "self"}}))
    assert any("self -> self" in p for p in problems_of(own))
