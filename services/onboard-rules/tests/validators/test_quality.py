"""Quality: edge cases and coverage. Everything here is a warning."""

from __future__ import annotations

import pytest
from onboard_rules.validators import Issue, ValidationContext, check_quality
from onboard_rules.validators.numbers import parse_number
from rule_schema import parse_rule

from .sample_catalog import CATALOG, sample_text


def run(text: str) -> list[str]:
    issues: list[Issue] = check_quality(parse_rule(text), ValidationContext(CATALOG))
    assert {i.severity for i in issues} <= {"warning"}  # quality never blocks submitting
    assert {i.category for i in issues} <= {"quality"}
    return [i.message for i in issues]


ROW_ON_THE_LINE = "| Oncology group, three sites | 3 | No | parent_plus_child | No |\n"


def test_a_threshold_with_an_example_on_the_line_and_both_sides_is_fine() -> None:
    # rule 1: "location_count is above 3"; examples have 1, 3 and 8
    msgs = run(sample_text("intake-account-structure"))
    assert not any("exactly 3" in m or "below and above 3" in m for m in msgs)


def test_a_missing_example_on_the_line_is_a_warning() -> None:
    text = sample_text("intake-account-structure").replace(ROW_ON_THE_LINE, "")
    assert ROW_ON_THE_LINE not in text
    msgs = run(text)
    assert any("no example has Locations exactly 3. Add one on the line." in m for m in msgs)


def test_examples_on_one_side_only_are_a_warning() -> None:
    text = sample_text("intake-account-structure").replace(
        "| Large group | 8 | No | parent_plus_child | Yes |\n", ""
    )
    assert any("do not go both below and above 3" in m for m in run(text))


def test_an_unconfirmed_threshold_is_not_checked_here() -> None:
    # rule 6's threshold is [$250K or $300K]: completeness reports it; quality stays quiet
    msgs = run(sample_text("credit-enhanced-docs"))
    assert not any("exactly" in m or "both below and above" in m for m in msgs)


def test_a_threshold_with_no_matching_example_column_says_so() -> None:
    text = sample_text("intake-account-structure").replace("| Locations |", "| Sites |")
    assert any("no column for 'Locations'" in m for m in run(text))


def test_a_missing_fallback_is_a_warning() -> None:
    msgs = run(sample_text("account-sequencing"))
    assert any("no 'Otherwise' step sets 'can_create'" in m for m in msgs)
    assert not any("no 'Otherwise'" in m for m in run(sample_text("credit-enhanced-docs")))


def test_match_all_rules_do_not_need_a_fallback() -> None:
    assert not any("no 'Otherwise'" in m for m in run(sample_text("packet-form-set")))


def test_an_outcome_value_no_example_shows_is_a_warning() -> None:
    # rule 10 sets auto_apply, but every example ends in human_review
    msgs = run(sample_text("document-confidence-routing"))
    assert any("no example shows 'review_route' being 'auto_apply'" in m for m in msgs)


def test_an_outcome_column_written_in_prose_is_not_compared() -> None:
    # rule 6's Result column says "Enhanced documentation", which cannot be compared with `yes`
    assert not any("no example shows" in m for m in run(sample_text("credit-enhanced-docs")))


def test_every_outcome_value_shown_gives_no_warning() -> None:
    assert not any("no example shows" in m for m in run(sample_text("intake-account-structure")))


def test_fewer_than_three_examples_is_a_warning() -> None:
    assert any("has 2 example(s); give at least 3" in m for m in run(sample_text("mdm-routing")))
    assert not any("example(s)" in m for m in run(sample_text("intake-account-structure")))


def test_two_examples_with_the_same_name_are_a_warning() -> None:
    text = sample_text("intake-account-structure").replace(
        "New site for known parent", "Single-site practice"
    )
    assert any("both named 'single-site practice'" in m for m in run(text))


def test_empty_notes_are_a_warning() -> None:
    text = sample_text("account-sequencing").split("## Notes")[0] + "## Notes\n"
    assert any("Notes section is empty" in m for m in run(text))


@pytest.mark.parametrize(
    ("text", "number"),
    [
        ("3", 3.0),
        ("$300,000", 300_000.0),
        ("$250K", 250_000.0),
        ("$20M", 20_000_000.0),
        ("1.5k", 1_500.0),
        ("-2", -2.0),
        ("2 days", None),
        ("yes", None),
        ("$", None),
        ("", None),
        ("2026-12-01", None),
    ],
)
def test_parse_number(text: str, number: float | None) -> None:
    assert parse_number(text) == number
