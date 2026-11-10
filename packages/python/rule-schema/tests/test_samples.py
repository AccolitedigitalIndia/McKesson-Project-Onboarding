"""Acceptance: the parser reads all 11 sample rules (Sample_Rules_Onboarding) into structure."""

from __future__ import annotations

from pathlib import Path

import pytest
from rule_schema import ActionKind, Operator, Rule, parse_rule, write_rule

SAMPLES = sorted((Path(__file__).parent / "samples").glob("*.md"))
IDS = [p.stem for p in SAMPLES]


def load(name: str) -> Rule:
    (path,) = [p for p in SAMPLES if p.stem.endswith(name)]
    return parse_rule(path.read_text(encoding="utf-8"))


def test_there_are_exactly_the_eleven_sample_rules() -> None:
    assert len(SAMPLES) == 11


@pytest.mark.parametrize("path", SAMPLES, ids=IDS)
def test_every_sample_parses_into_structure(path: Path) -> None:
    rule = parse_rule(path.read_text(encoding="utf-8"))
    assert rule.examples is not None
    assert rule.metadata.id and rule.statements and rule.examples.rows
    # every step is fully structured, except steps deliberately left open in [ ]
    for step in rule.statements:
        assert step.kind == "unconfirmed" or step.actions


@pytest.mark.parametrize("path", SAMPLES, ids=IDS)
def test_every_sample_is_written_back_exactly(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    assert write_rule(parse_rule(text)) == text


def test_samples_cover_the_two_kinds_and_the_match_policies() -> None:
    rules = [parse_rule(p.read_text(encoding="utf-8")) for p in SAMPLES]
    kinds = [r.metadata.kind for r in rules]
    assert kinds.count("decision table") == 4 and kinds.count("decision rule") == 7
    assert [r.metadata.id for r in rules if r.metadata.match == "all"] == ["packet-form-set"]


def test_rule_1_has_two_outcomes_with_their_own_default() -> None:
    rule = load("intake-account-structure")
    assert rule.metadata.produces == ["account_request_type", "bulk_upload"]
    assert [s.kind for s in rule.statements] == ["if", "if", "if", "if", "otherwise"]
    first = rule.statements[1]
    assert first.join == "and" and len(first.conditions) == 2
    assert (
        first.conditions[1].operator is Operator.IS and first.conditions[1].operands[0].text == "1"
    )
    assert rule.statements[3].conditions[0].operator is Operator.ABOVE


def test_rule_2_assumes_a_default_and_raises_a_flag() -> None:
    step = load("intake-existing-customer").statements[0]
    assert step.conditions[0].operator is Operator.NOT_STATED
    assert [a.kind for a in step.actions] == [ActionKind.ASSUME, ActionKind.FLAG]


def test_rule_4_collects_forms_and_keeps_open_parts_open() -> None:
    rule = load("packet-form-set")
    assert rule.metadata.kind == "decision table" and rule.metadata.match == "all"
    assert rule.statements[1].actions[0].operand is not None
    assert rule.statements[1].actions[0].operand.unconfirmed
    assert rule.statements[2].kind == "unconfirmed"
    assert rule.statements[3].conditions[0].operator is Operator.INCLUDES
    assert [a.kind for a in rule.statements[3].actions] == [ActionKind.ADD, ActionKind.ADD]


def test_rule_5_compares_lists() -> None:
    rule = load("credit-submission-complete")
    calc = rule.statements[0].actions[0]
    assert calc.kind is ActionKind.CALC and calc.expression is not None
    assert calc.expression.op == "minus" and calc.expression.left.unconfirmed
    assert rule.statements[2].conditions[0].operator is Operator.EMPTY
    assert rule.statements[3].conditions[0].operator is Operator.NOT_EMPTY


def test_rule_6_keeps_the_unconfirmed_threshold_and_effective_date() -> None:
    rule = load("credit-enhanced-docs")
    assert rule.metadata.effective == "[to be set]"
    threshold = rule.statements[0].conditions[0].operands[0]
    assert threshold.unconfirmed and threshold.text == "$250K or $300K, to be confirmed"


def test_rule_7_keeps_the_undocumented_conditions_open() -> None:
    kinds = [s.kind for s in load("shell-account-eligible").statements]
    assert kinds == ["if", "if", "unconfirmed", "otherwise"]


def test_rule_8_has_four_named_thresholds() -> None:
    rule = load("mdm-routing")
    names = [s.conditions[0].operands[0].text for s in rule.statements[:4]]
    assert names == ["T1", "T2", "T3", "T4"]
    assert all(s.conditions[0].operands[0].unconfirmed for s in rule.statements[:4])


def test_rule_9_does_date_arithmetic() -> None:
    rule = load("sla-due-date")
    calc = rule.statements[0].actions[0]
    assert calc.expression is not None and calc.expression.op == "plus"
    assert calc.expression.left.text == "start_date" and calc.expression.right.text == "2 days"


def test_rule_10_routes_everything_to_a_person_by_default() -> None:
    rule = load("document-confidence-routing")
    assert {s.actions[0].operand.text for s in rule.statements[:3] if s.actions[0].operand} == {
        "human_review"
    }


def test_rule_11_is_proposed_and_raises_priority() -> None:
    rule = load("queue-priority")
    assert rule.metadata.status == "proposed"
    assert rule.statements[2].actions[0].kind is ActionKind.RAISE
