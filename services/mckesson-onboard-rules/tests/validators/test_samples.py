"""The 11 sample rules through the full validation (`validate`), as the endpoints will call it."""

from __future__ import annotations

import pytest
from onboard_rules.schemas import IssueOut
from onboard_rules.validators import CATEGORIES, Issue, ValidationContext, validate
from rule_schema import Rule, parse_rule

from .sample_catalog import CATALOG, SAMPLES_DIR

TEXTS = {p.stem: p.read_text(encoding="utf-8") for p in sorted(SAMPLES_DIR.glob("*.md"))}
OTHERS: dict[str, Rule] = {r.metadata.id: r for r in map(parse_rule, TEXTS.values())}
CTX = ValidationContext(CATALOG, OTHERS)

# How many warnings each sample gets. Most are "still unconfirmed" or "listed but unused", which is
# what the sample document itself says is open. No sample has an error.
EXPECTED_WARNINGS = {
    "01-intake-account-structure": 3,
    "02-intake-existing-customer": 1,
    "03-account-sequencing": 1,
    "04-packet-form-set": 6,
    "05-credit-submission-complete": 5,
    "06-credit-enhanced-docs": 1,
    "07-shell-account-eligible": 3,
    "08-mdm-routing": 5,
    "09-sla-due-date": 4,
    "10-document-confidence-routing": 3,
    "11-queue-priority": 2,
}


def test_there_are_eleven_samples_and_a_count_for_each() -> None:
    assert sorted(TEXTS) == sorted(EXPECTED_WARNINGS)


@pytest.mark.parametrize("stem", sorted(TEXTS))
def test_a_sample_has_no_errors_and_the_expected_warnings(stem: str) -> None:
    report = validate(TEXTS[stem], CTX)
    assert report.valid, [i.message for i in report.errors]
    assert report.checks_run == list(CATEGORIES)
    assert len(report.warnings) == EXPECTED_WARNINGS[stem], [i.message for i in report.warnings]


def test_the_samples_do_not_conflict_with_each_other() -> None:
    for text in TEXTS.values():
        report = validate(text, CTX, ("conflicts",))
        assert report.errors == [] and report.warnings == []


def test_one_category_can_be_run_alone() -> None:
    report = validate(TEXTS["08-mdm-routing"], CTX, ("quality",))
    assert report.checks_run == ["quality"]
    assert {i.category for i in report.warnings} == {"quality"}


def test_the_same_input_always_gives_the_same_report() -> None:
    first = validate(TEXTS["04-packet-form-set"], CTX).to_dict()
    assert all(validate(TEXTS["04-packet-form-set"], CTX).to_dict() == first for _ in range(10))


def test_an_issue_has_the_same_fields_as_the_rule_api_returns() -> None:
    issue = Issue("error", "syntax", "x")
    assert set(issue.to_dict()) == set(IssueOut.model_fields)
    report = validate(TEXTS["08-mdm-routing"], CTX).to_dict()
    assert set(report) == {"valid", "errors", "warnings", "checks_run"}


def test_the_messages_are_plain_sentences_that_say_what_to_do() -> None:
    report = validate(TEXTS["01-intake-account-structure"], CTX)
    for issue in report.warnings:
        assert issue.message.endswith(".") and " " in issue.message
        assert "Traceback" not in issue.message and "None" not in issue.message
