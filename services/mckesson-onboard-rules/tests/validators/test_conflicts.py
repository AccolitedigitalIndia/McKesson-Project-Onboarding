"""Conflicts: seeded rules that overlap, and the overlap logic on its own."""

from __future__ import annotations

import pytest
from onboard_rules.validators import Issue, ValidationContext, check_conflicts
from onboard_rules.validators.conflicts import Cat, Num, Opaque, intersect
from rule_schema import Rule, parse_rule

from .sample_catalog import CATALOG, SEEDS_DIR


def seed(name: str) -> Rule:
    return parse_rule((SEEDS_DIR / f"{name}.md").read_text(encoding="utf-8"))


def conflicts(rule: Rule, *others: Rule) -> list[Issue]:
    ctx = ValidationContext(CATALOG, {o.metadata.id: o for o in others})
    return check_conflicts(rule, ctx)


def rule_with(steps: str, uses: str = "[a, b]") -> Rule:
    return parse_rule(
        f"""---
id: probe
name: Probe
kind: decision rule
owner: Test
version: 1
uses: {uses}
produces: [p]
---

## What It Does

Probe.

## Rule

{steps}

## Examples

| Example | A |
| --- | --- |
| One | 1 |

## Notes

Probe.
"""
    )


# --- seeded rules (acceptance: overlapping conditions are flagged) -----------------------


def test_overlapping_conditions_with_different_values_are_an_error() -> None:
    (issue,) = conflicts(seed("path_overlap"), seed("path_base"))
    assert (issue.severity, issue.category, issue.rule_id) == ("error", "conflicts", "path-overlap")
    assert "'path-base'" in issue.message and "'path'" in issue.message
    assert "step 1 here" in issue.message and "step 1 in 'path-base'" in issue.message
    assert "Decide which rule should win" in issue.message


def test_the_check_reads_the_same_in_both_directions() -> None:
    (issue,) = conflicts(seed("path_base"), seed("path_overlap"))
    assert issue.severity == "error" and "'path-overlap'" in issue.message


def test_conditions_that_cannot_both_hold_do_not_conflict() -> None:
    assert conflicts(seed("path_disjoint"), seed("path_base")) == []


def test_overlap_with_the_same_value_is_only_a_warning() -> None:
    (issue,) = conflicts(seed("path_same_value"), seed("path_base"))
    assert issue.severity == "warning" and "may be redundant" in issue.message


def test_an_unconfirmed_value_means_overlap_cannot_be_ruled_out() -> None:
    (issue,) = conflicts(seed("path_unconfirmed"), seed("path_base"))
    assert issue.severity == "warning" and "cannot be ruled out" in issue.message


def test_two_steps_with_the_same_conditions_and_different_values_are_an_error() -> None:
    (issue,) = conflicts(seed("path_self_conflict"))
    assert issue.severity == "error"
    assert "steps 1 and 2 have the same conditions" in issue.message
    assert "step 2 can never take effect" in issue.message


def test_a_rule_is_not_compared_with_itself() -> None:
    base = seed("path_base")
    assert conflicts(base, base) == []


def test_rules_that_set_different_outcomes_do_not_conflict() -> None:
    other = parse_rule(
        (SEEDS_DIR / "path_base.md")
        .read_text(encoding="utf-8")
        .replace("set path to", "set bulk_upload to")
        .replace("produces: [path]", "produces: [bulk_upload]")
    )
    assert conflicts(seed("path_overlap"), other) == []


# --- how "can both apply" is decided ------------------------------------------------------


def named(rule: Rule, rule_id: str) -> Rule:
    """The same rule under another id."""
    return rule.model_copy(update={"metadata": rule.metadata.model_copy(update={"id": rule_id})})


def clash(a: str, b: str) -> list[Issue]:
    """Issues for a rule whose only step is `a`, checked against a rule whose only step is `b`."""
    mine = rule_with(f"1. If {a}, then set p to one.\n2. Otherwise, set p to three.")
    theirs = named(
        rule_with(f"1. If {b}, then set p to two.\n2. Otherwise, set p to three."), "other"
    )
    return check_conflicts(mine, ValidationContext(CATALOG, {"other": theirs}))


@pytest.mark.parametrize(
    ("a", "b", "overlaps"),
    [
        ("a is at least 10", "a is below 10", False),  # 10 is on one side only
        ("a is at least 10", "a is at most 10", True),  # both include 10
        ("a is above 10", "a is at most 10", False),
        ("a is above 5", "a is below 8", True),
        ("a is 3", "a is above 3", False),
        ("a is 3", "a is at least 3", True),
        ("a is not 3", "a is 3", False),
        ("a is yes", "a is no", False),
        ("a is yes", "a is yes", True),
        ("a is yes", "a is not stated", False),
        ("a is not stated", "a is empty", True),
        ("a is one of [x, y]", "a is y", True),
        ("a is one of [x, y]", "a is z", False),
        ("a is not x", "a is one of [x]", False),
        ("a includes MID", "a includes 340B", True),  # a multi-valued fact can hold both
        ("a is above 5", "b is below 3", True),  # different facts never exclude each other
    ],
)
def test_overlap_of_two_conditions(a: str, b: str, overlaps: bool) -> None:
    found = clash(a, b)
    assert bool(found) is overlaps, [i.message for i in found]
    if overlaps:
        assert found[0].severity == "error"  # different values: one and two


def test_all_of_and_any_of_conditions() -> None:
    both = "a is above 5 and b is yes"
    # `or`: b can be yes in both, so the two steps overlap
    assert clash(both, "a is below 3 or b is yes")
    # `or` where neither alternative can hold together with `both`
    assert clash(both, "a is below 3 or b is no") == []
    # a number against a word cannot be compared, so the check says it cannot rule overlap out
    (unknown,) = clash(both, "a is below 3 or a is yes")
    assert unknown.severity == "warning" and "cannot be ruled out" in unknown.message
    # `and` that contradicts itself never applies, so it cannot overlap anything
    assert clash("a is above 5 and a is below 3", "a is above 1") == []


def test_intersect_ranges_words_and_unknowns() -> None:
    assert intersect(Num(lo=5, lo_inc=False), Num(hi=8, hi_inc=False)) == Num(5, False, 8, False)
    assert intersect(Num(lo=5, lo_inc=False), Num(hi=5)) is None
    assert intersect(Cat(allowed=frozenset({"a"})), Cat(forbidden=frozenset({"a"}))) is None
    assert isinstance(intersect(Num(), Cat()), Opaque)
    assert isinstance(intersect(Opaque("x"), Num()), Opaque)
