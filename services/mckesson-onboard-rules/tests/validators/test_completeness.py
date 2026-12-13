"""Completeness: facts exist, the header matches the steps, and open parts are called out."""

from __future__ import annotations

from onboard_rules.validators import Issue, ValidationContext, check_completeness
from rule_schema import parse_rule

from .sample_catalog import CATALOG, sample_text


def run(text: str) -> list[Issue]:
    return check_completeness(parse_rule(text), ValidationContext(CATALOG))


def errors(issues: list[Issue]) -> list[str]:
    return [i.message for i in issues if i.severity == "error"]


def warnings(issues: list[Issue]) -> list[str]:
    return [i.message for i in issues if i.severity == "warning"]


def test_a_fact_that_is_not_in_the_catalog_is_an_error() -> None:
    text = sample_text("credit-enhanced-docs").replace("est_drug_spend", "made_up_fact")
    msgs = errors(run(text))
    assert any("'made_up_fact' in uses is not in the fact catalog" in m for m in msgs)
    # it is listed in uses, so the step that reads it does not get a second error
    assert not any("step 1 reads 'made_up_fact'" in m for m in msgs)


def test_an_outcome_that_is_not_in_the_catalog_is_an_error() -> None:
    text = sample_text("credit-enhanced-docs").replace("enhanced_docs_required", "bogus_outcome")
    assert any("'bogus_outcome' in produces is not an outcome" in m for m in errors(run(text)))


def test_a_step_may_not_read_a_fact_the_header_does_not_list() -> None:
    text = sample_text("account-sequencing").replace(
        "uses: [account_hierarchy, parent_account_number]", "uses: [account_hierarchy]"
    )
    msgs = errors(run(text))
    assert any(
        "step 2 reads 'parent_account_number', but the header's uses does not list" in m
        for m in msgs
    )
    assert any("step 3 reads 'parent_account_number'" in m for m in msgs)


def test_a_step_may_not_read_an_unknown_fact_that_is_not_listed() -> None:
    text = sample_text("account-sequencing").replace(
        "parent_account_number is issued", "mystery_fact is issued"
    )
    assert any("'mystery_fact', which is not in the fact catalog" in m for m in errors(run(text)))


def test_a_step_may_not_set_an_outcome_the_header_does_not_list() -> None:
    text = sample_text("intake-account-structure").replace(
        "produces: [account_request_type, bulk_upload]", "produces: [account_request_type]"
    )
    msgs = errors(run(text))
    assert any(
        "step 4 sets 'bulk_upload', but the header's produces does not list it" in m for m in msgs
    )


def test_a_step_may_read_an_outcome_an_earlier_step_set() -> None:
    # rule 5 reads missing_documents in steps 3 and 4; steps 1 and 2 set it
    assert errors(run(sample_text("credit-submission-complete"))) == []


def test_an_unused_header_entry_is_a_warning() -> None:
    msgs = warnings(run(sample_text("intake-account-structure")))
    assert any("'existing_customer' is listed in uses, but no step reads it" in m for m in msgs)


def test_a_flag_that_produces_does_not_list_is_a_warning_not_an_error() -> None:
    issues = run(sample_text("credit-submission-complete"))
    assert any("raises the flag 'hold_submission'" in m for m in warnings(issues))
    assert errors(issues) == []


def test_every_unconfirmed_value_is_reported() -> None:
    msgs = warnings(run(sample_text("mdm-routing")))
    for t in ("T1", "T2", "T3", "T4"):
        assert any(f"[{t}]" in m for m in msgs)


def test_an_open_step_is_reported_and_not_checked() -> None:
    msgs = warnings(run(sample_text("shell-account-eligible")))
    assert any(m.startswith("step 3 is still open and is not checked") for m in msgs)


def test_an_outcome_nothing_sets_is_a_warning() -> None:
    text = sample_text("credit-enhanced-docs").replace(
        "produces: [enhanced_docs_required]", "produces: [enhanced_docs_required, priority]"
    )
    assert any(
        "'priority' is listed in produces, but no step sets it" in m for m in warnings(run(text))
    )


def test_a_clean_rule_has_no_errors_and_the_issues_carry_the_rule_id() -> None:
    issues = run(sample_text("account-sequencing"))
    assert issues == []
    issues = run(sample_text("mdm-routing"))
    assert {i.rule_id for i in issues} == {"mdm-routing"}
