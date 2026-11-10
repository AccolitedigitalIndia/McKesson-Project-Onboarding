"""The validators with the real data catalog, lists, lookups, value types and read-only copies."""

from __future__ import annotations

import pytest
from onboard_rules.domain.catalog import load_catalog
from onboard_rules.validators import (
    CatalogAdapter,
    Issue,
    StaticCatalog,
    ValidationContext,
    check_completeness,
    check_conflicts,
    check_quality,
    validate,
)
from rule_schema import Rule, parse_rule

from .sample_catalog import SAMPLES_DIR
from .test_conflicts import clash, named, rule_with

FIXTURES = SAMPLES_DIR.parent / "fixtures_v2"
CATALOG = CatalogAdapter(load_catalog())

DOCUMENT_LIST = """---
id: documents-per-archetype
name: Documents per archetype
kind: list
owner: Onboarding
version: 1
columns: [archetype, required_documents]
---

## What It Does

The documents asked of each customer type.

## Values

| Customer type | Required documents |
| --- | --- |
| GPO | W-9 |
| Other | W-9, Bank statement |

## Notes

Sample data.
"""


def fixture(name: str) -> str:
    return (FIXTURES / f"{name}.md").read_text(encoding="utf-8")


def rule(text: str) -> Rule:
    return parse_rule(text)


def errors(issues: list[Issue]) -> list[str]:
    return [i.message for i in issues if i.severity == "error"]


def warnings(issues: list[Issue]) -> list[str]:
    return [i.message for i in issues if i.severity == "warning"]


def completeness(text: str, *others: str) -> list[Issue]:
    rules = {r.metadata.id: r for r in map(parse_rule, others)}
    return check_completeness(rule(text), ValidationContext(CATALOG, rules))


# --- the data catalog adapter -------------------------------------------------------------


def test_the_adapter_answers_for_facts_outcomes_labels_and_values() -> None:
    assert CATALOG.has_fact("license_state") and not CATALOG.has_outcome("license_state")
    assert CATALOG.has_outcome("path") and not CATALOG.has_fact("path")
    assert CATALOG.label("annual_spend") == "Annual spend"
    assert CATALOG.label("nonsense") is None
    assert CATALOG.check_value("annual_spend", "$20,000,000") is None
    assert "not a valid" in (CATALOG.check_value("annual_spend", "lots") or "")
    assert CATALOG.check_value("license_state", "Ohio") is None
    assert "License state" in (CATALOG.check_value("license_state", "Narnia") or "")
    assert CATALOG.check_value("nonsense", "anything") is None
    assert CATALOG.collected("address_group") is False
    assert CATALOG.collected("annual_spend") is True
    assert CATALOG.collected("path") is None


# --- values that must fit their fact -----------------------------------------------------


def test_a_data_validation_with_a_date_window_and_real_facts_is_complete() -> None:
    assert errors(completeness(fixture("ohio-tddd"))) == []


def test_a_step_value_that_does_not_fit_the_fact_is_an_error() -> None:
    text = fixture("ohio-tddd").replace("license_state is not Ohio", "license_state is not Narnia")
    assert any(
        m.startswith("step 1: 'Narnia' is not a valid state value")
        for m in errors(completeness(text))
    )


def test_an_outcome_value_that_is_not_allowed_is_an_error() -> None:
    text = fixture("ohio-tddd").replace(
        "set tddd_requirement_met to no", "set tddd_requirement_met to maybe"
    )
    assert any(
        m.startswith("step 3: 'maybe' is not a valid yes/no") for m in errors(completeness(text))
    )


def test_an_example_cell_that_does_not_fit_its_column_is_an_error() -> None:
    text = fixture("ohio-tddd").replace("| Not Ohio | Texas |", "| Not Ohio | Narnia |")
    msgs = errors(completeness(text))
    assert any("example 1 ('Not Ohio'), column 'License state'" in m for m in msgs)


def test_an_empty_example_cell_means_the_fact_is_unset() -> None:
    # the first example of the fixture leaves the exemption date empty
    assert not any("Exemption date" in m for m in errors(completeness(fixture("ohio-tddd"))))


def test_a_unconfirmed_value_is_not_type_checked() -> None:
    text = fixture("ohio-tddd").replace(
        "license_state is not Ohio", "license_state is not [pending state]"
    )
    assert errors(completeness(text)) == []


def test_the_date_window_reads_the_other_fact() -> None:
    text = fixture("ohio-tddd").replace(
        "uses: [license_state, tddd_exemption_signed, tddd_exemption_date, evaluation_date]",
        "uses: [license_state, tddd_exemption_signed, tddd_exemption_date]",
    )
    assert any("step 2 reads 'evaluation_date'" in m for m in errors(completeness(text)))


def test_a_fact_that_is_not_collected_at_intake_is_a_warning() -> None:
    text = fixture("ohio-tddd").replace(
        "uses: [license_state,", "uses: [address_group, license_state,"
    )
    assert any(
        "does not collect 'Address group' at intake" in m for m in warnings(completeness(text))
    )


def test_a_static_catalog_knows_no_types_so_it_checks_no_values() -> None:
    cat = StaticCatalog({"a": "A"}, {"p": "P"})
    assert cat.check_value("a", "anything") is None and cat.collected("a") is None


# --- lists and lookups -------------------------------------------------------------------


def test_a_rule_that_reads_a_list_needs_the_list_to_exist() -> None:
    msgs = errors(completeness(fixture("required-documents")))
    assert any("the list 'documents-per-archetype' does not exist" in m for m in msgs)
    assert errors(completeness(fixture("required-documents"), DOCUMENT_LIST)) == []


def test_a_lookup_must_name_a_column_the_list_has() -> None:
    text = fixture("required-documents").replace(
        "add the required_documents in documents-per-archetype",
        "add the required_documentz in documents-per-archetype",
    )
    msgs = errors(completeness(text, DOCUMENT_LIST))
    assert any(
        "asks the list 'documents-per-archetype' for 'required_documentz'" in m for m in msgs
    )
    assert "columns are: archetype, required_documents" in " ".join(msgs)


def test_a_lookup_needs_its_list_in_the_header() -> None:
    text = fixture("required-documents").replace("lists: [documents-per-archetype]\n", "")
    assert any(
        "the header's lists does not list it" in m
        for m in errors(completeness(text, DOCUMENT_LIST))
    )


def test_a_lookup_reads_its_key_fact_and_writes_its_outcome() -> None:
    text = fixture("required-documents").replace(
        "uses: [archetype, license_state]", "uses: [license_state]"
    )
    assert any("step 1 reads 'archetype'" in m for m in errors(completeness(text, DOCUMENT_LIST)))
    text = fixture("required-documents").replace(
        "produces: [required_documents]", "produces: [path]"
    )
    assert any(
        "step 1 sets 'required_documents'" in m for m in errors(completeness(text, DOCUMENT_LIST))
    )


def test_a_list_is_checked_against_the_catalog() -> None:
    assert errors(completeness(fixture("state-groups"))) == []
    text = fixture("state-groups").replace("| Ohio | D |", "| Ohio | Z |")
    assert any("row 3 ('Ohio'), column 'Address group'" in m for m in errors(completeness(text)))
    text = fixture("state-groups").replace(
        "[license_state, address_group]", "[license_state, made_up]"
    )
    assert any(
        "the column 'made_up' is not in the fact catalog" in m for m in errors(completeness(text))
    )


def test_a_list_has_no_steps_so_nothing_is_missing_or_unused() -> None:
    assert warnings(completeness(fixture("state-groups"))) == []
    assert check_quality(rule(fixture("state-groups")), ValidationContext(CATALOG)) == []


# --- conflicts: independent facts, copies, date windows ----------------------------------


def test_steps_on_different_facts_that_can_both_apply_are_a_warning() -> None:
    (issue,) = clash("a is above 5", "b is below 3")
    assert issue.severity == "warning" and "from different facts" in issue.message


def test_independent_steps_that_agree_are_not_reported() -> None:
    mine = rule_with("1. If a is above 5, then set p to one.\n2. Otherwise, set p to three.")
    theirs = named(
        rule_with("1. If b is below 3, then set p to one.\n2. Otherwise, set p to three."), "other"
    )
    assert check_conflicts(mine, ValidationContext(CATALOG, {"other": theirs})) == []


def test_an_edited_read_only_copy_is_an_error() -> None:
    approved = rule(fixture("ohio-tddd"))
    edited = rule(
        fixture("ohio-tddd").replace(
            "set tddd_requirement_met to no", "set tddd_requirement_met to yes"
        )
    )
    (issue,) = check_conflicts(edited, ValidationContext(CATALOG, stored={"ohio-tddd": approved}))
    assert issue.severity == "error" and "read-only copy" in issue.message
    assert "MDM Provider Account State Licensing Rules" in issue.message


def test_a_copy_with_only_a_new_version_and_date_is_not_an_edit() -> None:
    approved = rule(fixture("ohio-tddd"))
    text = fixture("ohio-tddd")
    text = text.replace("\nversion: 1\n", "\nversion: 2\n")
    text = text.replace("effective: 2026-01-01", "effective: 2026-06-01")
    restamped = rule(text)
    assert (
        check_conflicts(restamped, ValidationContext(CATALOG, stored={"ohio-tddd": approved})) == []
    )


def test_a_rule_that_is_not_a_copy_may_differ_from_its_stored_version() -> None:
    base = rule(fixture("required-documents"))
    changed = rule(fixture("required-documents").replace("State license copy", "W-9"))
    assert (
        check_conflicts(changed, ValidationContext(CATALOG, stored={"required-documents": base}))
        == []
    )


def test_two_date_windows_cannot_be_compared() -> None:
    mine = rule_with(
        "1. If a is within 1 year before b, then set p to one.\n2. Otherwise, set p to z."
    )
    theirs = named(
        rule_with(
            "1. If a is within 2 years before b, then set p to two.\n2. Otherwise, set p to z."
        ),
        "other",
    )
    (issue,) = check_conflicts(mine, ValidationContext(CATALOG, {"other": theirs}))
    assert issue.severity == "warning" and "cannot be ruled out" in issue.message


# --- the whole thing ---------------------------------------------------------------------


@pytest.mark.parametrize("name", ["state-groups", "required-documents", "ohio-tddd"])
def test_validate_runs_on_every_kind(name: str) -> None:
    ctx = ValidationContext(CATALOG, {"documents-per-archetype": rule(DOCUMENT_LIST)})
    report = validate(fixture(name), ctx)
    assert report.valid, [i.message for i in report.errors]
    assert report.checks_run == ["syntax", "completeness", "conflicts", "quality"]
