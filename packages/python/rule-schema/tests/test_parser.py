"""The grammar: header, sections and every step form."""

from __future__ import annotations

import pytest
from rule_schema import ActionKind, Operator, parse_rule
from rule_schema.statements import parse_statement, render_statement

BASE = """---
id: monitored-path
name: Monitored path
kind: decision rule
owner: Sales Ops
version: 3
effective: 2026-12-01
uses: [health_system, annual_spend]
produces: [path]
---

## What It Does

Decides the path.

## Rule

1. If health_system is yes, then set path to monitored.
2. If annual_spend is above $20,000,000, then set path to monitored.
3. Otherwise, set path to automated.

## Examples

| Example | Health system | Spend | Path |
| --- | --- | --- | --- |
| Small clinic | No | $2,000,000 | automated |

## Notes

Threshold needs confirmation.
"""


def test_header_and_sections_are_read() -> None:
    rule = parse_rule(BASE)
    m = rule.metadata
    assert (m.id, m.name, m.kind, m.owner, m.version) == (
        "monitored-path",
        "Monitored path",
        "decision rule",
        "Sales Ops",
        3,
    )
    assert m.effective == "2026-12-01" and m.status is None and m.match == "first"
    assert m.uses == ["health_system", "annual_spend"] and m.produces == ["path"]
    assert rule.what_it_does == "Decides the path."
    assert len(rule.statements) == 3
    assert rule.examples is not None
    assert rule.examples.headers == ["Example", "Health system", "Spend", "Path"]
    assert rule.examples.rows == [["Small clinic", "No", "$2,000,000", "automated"]]
    assert rule.notes == "Threshold needs confirmation."


def test_header_field_order_does_not_matter() -> None:
    reordered = BASE.replace(
        "id: monitored-path\nname: Monitored path\n", "name: Monitored path\nid: monitored-path\n"
    )
    assert parse_rule(reordered) == parse_rule(BASE)


def test_notes_may_be_empty() -> None:
    rule = parse_rule(BASE.replace("Threshold needs confirmation.\n", ""))
    assert rule.notes == ""


def test_windows_line_endings_and_a_byte_order_mark_are_accepted() -> None:
    assert parse_rule("﻿" + BASE.replace("\n", "\r\n")) == parse_rule(BASE)


@pytest.mark.parametrize(
    ("text", "canonical"),
    [
        ("If a is yes, then set x to no.", "If a is yes, then set x to no."),
        ("If a is above 3 and b is at most $5,000, then set x to high.", None),
        ("If a is below 3 or b is not stated, then set x to low.", None),
        ("If a is at least 3, then set x to y and flag z.", None),
        ("If a is not 3, then flag z.", None),
        ("If a is not stated, then assume a is no and flag assumed.", None),
        ("If a is empty, then set x to yes.", None),
        ("If a is not empty, then set x to no.", None),
        ("If a includes MID, then add MID forms to f and add agreement to f.", None),
        ("If a is one of [TX, CA, AZ], then set x to yes.", None),
        ('If a is "bank and credit", then set x to yes.', None),
        ("If a is above [T1], then set x to senior.", None),
        ("Otherwise, set x to standard.", None),
        ("Otherwise, set due to start_date plus 14 days.", None),
        ("Otherwise, set missing to [required list] minus received.", None),
        ("If a is above 3, then raise priority one level.", None),
        ("[Further conditions are not documented.]", None),
    ],
)
def test_every_step_form_reads_and_prints_back_the_same(text: str, canonical: str | None) -> None:
    assert render_statement(parse_statement(text, 1)) == (canonical or text)


def test_a_step_is_structured_into_conditions_and_actions() -> None:
    st = parse_statement(
        "If a is above 3 and b is one of [x, y], then set out to high and flag z.", 5
    )
    assert st.kind == "if" and st.join == "and"
    assert [c.fact for c in st.conditions] == ["a", "b"]
    assert st.conditions[0].operator is Operator.ABOVE
    assert [o.text for o in st.conditions[1].operands] == ["x", "y"]
    assert [a.kind for a in st.actions] == [ActionKind.SET, ActionKind.FLAG]
    assert st.actions[0].target == "out" and st.actions[0].operand is not None
    assert st.actions[0].operand.text == "high" and not st.actions[0].operand.unconfirmed


def test_brackets_mark_a_value_as_unconfirmed_and_commas_inside_are_kept() -> None:
    st = parse_statement("If a is above [$250K or $300K, to be confirmed], then flag z.", 1)
    operand = st.conditions[0].operands[0]
    assert operand.unconfirmed and operand.text == "$250K or $300K, to be confirmed"


def test_numbers_with_commas_are_a_single_value() -> None:
    st = parse_statement("If a is above $20,000,000, then flag z.", 1)
    assert st.conditions[0].operands[0].text == "$20,000,000"


def test_otherwise_closes_each_outcome_separately() -> None:
    text = BASE.replace(
        "3. Otherwise, set path to automated.",
        "3. Otherwise, set path to automated.\n4. Otherwise, set other to yes.",
    )
    assert len(parse_rule(text).statements) == 4


def test_match_all_allows_any_step_order() -> None:
    text = BASE.replace("kind: decision rule", "kind: decision rule\nmatch: all").replace(
        "3. Otherwise, set path to automated.",
        "3. Otherwise, set path to automated.\n4. If a is yes, then set path to x.",
    )
    assert parse_rule(text).metadata.match == "all"
