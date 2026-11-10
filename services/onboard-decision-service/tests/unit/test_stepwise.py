"""The interim step evaluator, on rules written in the shared step grammar."""

from __future__ import annotations

from typing import Any

import pytest
from app.engine import EvaluationError, StepEvaluator
from rule_schema import parse_rule

from tests.fakes import CREDIT_V1, STRUCTURE, UNCONFIRMED

ev = StepEvaluator()


def run(text: str, facts: dict[str, Any]) -> Any:
    return ev.evaluate(parse_rule(text), facts)


def test_money_threshold_above_and_otherwise() -> None:
    assert run(CREDIT_V1, {"est_drug_spend": 400_000}).outputs == {"enhanced_docs_required": True}
    low = run(CREDIT_V1, {"est_drug_spend": "$299K"})
    assert low.outputs == {"enhanced_docs_required": False}
    assert low.matched_steps == [2]  # only the Otherwise step applied


def test_boundary_is_not_above() -> None:
    assert run(CREDIT_V1, {"est_drug_spend": 300_000}).outputs == {"enhanced_docs_required": False}


def test_first_match_per_outcome_and_independent_outcomes() -> None:
    r = run(STRUCTURE, {"existing_parent_account": False, "location_count": 8})
    assert r.outputs == {"account_request_type": "parent_plus_child", "bulk_upload": True}
    assert r.matched_steps == [3, 4]

    r = run(STRUCTURE, {"existing_parent_account": "yes", "location_count": 1})
    assert r.outputs == {"account_request_type": "child_only", "bulk_upload": False}


def test_missing_fact_satisfies_no_comparison() -> None:
    r = run(STRUCTURE, {"location_count": 2})  # existing_parent_account not stated
    assert "account_request_type" not in r.outputs
    assert r.outputs["bulk_upload"] is False


def test_assume_runs_first_and_sets_flag() -> None:
    rule = """---
id: existing-customer
name: Existing customer
kind: decision rule
owner: Ops
version: 1
uses: [existing_customer]
produces: [intake_path, assumption_flag]
---

## What It Does

Decides the intake path.

## Rule

1. If existing_customer is not stated, then assume existing_customer is no and flag assumption_flag.
2. If existing_customer is no, then set intake_path to standard.
3. If existing_customer is yes, then set intake_path to manual.

## Examples

| Example | In | Out |
| --- | --- | --- |
| New | no | standard |

## Notes
"""
    r = run(rule, {})
    assert r.outputs == {"intake_path": "standard"}
    assert r.flags == ["assumption_flag"]
    assert r.effective_facts == {"existing_customer": False}
    assert r.matched_steps == [1, 2]

    r = run(rule, {"existing_customer": True})
    assert r.outputs == {"intake_path": "manual"} and r.flags == []


def test_unconfirmed_value_is_refused_not_guessed() -> None:
    with pytest.raises(EvaluationError, match="not confirmed yet"):
        run(UNCONFIRMED, {"est_drug_spend": 1})


def test_ordering_on_non_numbers_is_an_error() -> None:
    with pytest.raises(EvaluationError, match="must be numbers"):
        run(CREDIT_V1, {"est_drug_spend": "a lot"})


def test_unsupported_action_is_refused() -> None:
    rule = CREDIT_V1.replace(
        "then set enhanced_docs_required to yes", "then raise enhanced_docs_required one level"
    )
    with pytest.raises(EvaluationError, match="not supported"):
        run(rule, {"est_drug_spend": 400_000})


def test_date_window_condition_is_refused_whatever_the_facts() -> None:
    rule = CREDIT_V1.replace(
        "est_drug_spend is above $300,000", "est_drug_spend is within 1 year before est_drug_spend"
    )
    with pytest.raises(EvaluationError, match="date-window"):
        run(rule, {})  # refused up front, not only when the step would be reached


def test_always_step_applies_to_every_case() -> None:
    rule = CREDIT_V1.replace("version: 1\n", "version: 1\nmatch: all\n").replace(
        "2. Otherwise, set enhanced_docs_required to no.",
        "2. Always, flag always_ran.",
    )
    r = run(rule, {"est_drug_spend": 1})
    assert "always_ran" in r.flags and 2 in r.matched_steps


def test_no_applicable_step_decides_nothing() -> None:
    rule = CREDIT_V1.split("2. Otherwise")[0] + "\n## Examples" + CREDIT_V1.split("## Examples")[1]
    r = run(rule, {"est_drug_spend": 1})
    assert not r.decided and r.outputs == {}
