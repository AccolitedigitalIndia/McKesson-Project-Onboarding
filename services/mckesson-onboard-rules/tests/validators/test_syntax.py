"""Syntax check: the WI-5 grammar, reported as issues."""

from __future__ import annotations

import pytest
from onboard_rules.validators import ValidationContext, check_syntax, validate

from .sample_catalog import CATALOG, SAMPLES_DIR, sample_text

SAMPLE_NAMES = sorted(p.stem for p in SAMPLES_DIR.glob("*.md"))


@pytest.mark.parametrize("stem", SAMPLE_NAMES)
def test_every_sample_rule_passes_the_syntax_check(stem: str) -> None:
    rule, issues = check_syntax((SAMPLES_DIR / f"{stem}.md").read_text(encoding="utf-8"))
    assert rule is not None and issues == []


def test_a_header_problem_is_an_error_with_a_line_and_the_rule_id() -> None:
    text = sample_text("credit-enhanced-docs").replace(
        "owner: Credit / Underwriting (suggested)\n", ""
    )
    rule, issues = check_syntax(text)
    assert rule is None
    (issue,) = issues
    assert (issue.severity, issue.category, issue.section) == ("error", "syntax", "header")
    assert issue.rule_id == "credit-enhanced-docs"
    assert issue.message.startswith("line ") and "'owner' field is missing" in issue.message


def test_a_problem_in_a_step_names_the_rule_section() -> None:
    text = sample_text("credit-enhanced-docs").replace(
        "then set enhanced_docs_required to yes.", "then it is yes."
    )
    _, (issue,) = check_syntax(text)
    assert issue.section == "Rule" and "cannot read this action" in issue.message


def test_a_problem_with_the_whole_file_has_no_line_number() -> None:
    text = sample_text("credit-enhanced-docs").replace("## Notes", "## Aside")
    _, (issue,) = check_syntax(text)
    assert "unknown section" in issue.message
    text = sample_text("credit-enhanced-docs").split("## Examples")[0]
    _, (issue,) = check_syntax(text)
    assert issue.message == "the 'Examples' section is missing"


def test_an_unreadable_rule_stops_the_other_checks() -> None:
    report = validate("not a rule", ValidationContext(CATALOG))
    assert not report.valid
    assert report.checks_run == ["syntax"]
    assert [i.category for i in report.errors] == ["syntax"] and report.warnings == []
