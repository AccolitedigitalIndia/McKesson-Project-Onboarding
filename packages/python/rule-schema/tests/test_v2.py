"""Grammar v2: more kinds, source fields, lists, `Always`, date windows and list lookups."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest
from rule_schema import (
    GRAMMAR_VERSION,
    ActionKind,
    Operator,
    RuleParseError,
    parse_rule,
    write_rule,
)
from rule_schema.statements import parse_statement, render_statement

from .test_parser import BASE

FIXTURES = sorted((Path(__file__).parent / "fixtures_v2").glob("*.md"))


def fixture(name: str) -> str:
    return (Path(__file__).parent / "fixtures_v2" / f"{name}.md").read_text(encoding="utf-8")


def test_the_grammar_version_is_exported() -> None:
    assert GRAMMAR_VERSION == "2"


@pytest.mark.parametrize("path", FIXTURES, ids=[p.stem for p in FIXTURES])
def test_fixtures_are_written_back_exactly_and_round_trip(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    rule = parse_rule(text)
    assert write_rule(rule) == text
    assert parse_rule(write_rule(rule)) == rule


def test_a_list_has_columns_and_a_values_table_and_no_steps() -> None:
    rule = parse_rule(fixture("state-groups"))
    m = rule.metadata
    assert m.kind == "list" and m.columns == ["license_state", "address_group"]
    assert m.uses == [] and m.produces == [] and m.lists == []
    assert (m.source, m.source_version) == (
        "MDM Provider Account State Licensing Rules",
        "10/27/2026",
    )
    assert rule.statements == [] and rule.examples is None
    assert rule.values is not None and rule.values.rows[2] == ["Ohio", "D"]


def test_a_data_requirement_can_collect_with_always_steps_and_a_list_lookup() -> None:
    rule = parse_rule(fixture("required-documents"))
    assert rule.metadata.kind == "data requirement" and rule.metadata.match == "all"
    assert rule.metadata.lists == ["documents-per-archetype"]
    first, second = rule.statements
    assert first.kind == "always" and first.conditions == []
    (lookup,) = first.actions
    assert lookup.kind is ActionKind.LOOKUP and lookup.target == "required_documents"
    assert lookup.lookup is not None
    assert (lookup.lookup.list_id, lookup.lookup.column, lookup.lookup.by) == (
        "documents-per-archetype",
        "required_documents",
        "archetype",
    )
    assert second.actions[0].kind is ActionKind.ADD


def test_a_date_window_condition_keeps_the_length_of_time_and_the_other_fact() -> None:
    rule = parse_rule(fixture("ohio-tddd"))
    cond = rule.statements[1].conditions[1]
    assert cond.fact == "tddd_exemption_date" and cond.operator is Operator.WITHIN
    assert [o.text for o in cond.operands] == ["1 year", "evaluation_date"]


@pytest.mark.parametrize(
    "text",
    [
        "Always, add State license copy to required_documents.",
        "Always, add the docs in some-list for archetype to required_documents.",
        "Always, flag review and add X to y.",
        "If a is within 1 year before b, then flag z.",
        "If a is within 30 days before b and c is yes, then set x to no.",
        "If a is within 6 months before b, then flag z.",
    ],
)
def test_the_new_step_forms_print_back_the_same(text: str) -> None:
    assert render_statement(parse_statement(text, 1)) == text


# (name, change to the valid rule, line marker or None, message part)
Marker = str | None
CASES: list[tuple[str, Callable[[str], str], Marker, str]] = [
    (
        "Always needs match all",
        lambda t: t.replace("3. Otherwise, set path to automated.", "3. Always, flag z."),
        "Always,",
        "needs 'match: all'",
    ),
    (
        "is within needs a length of time",
        lambda t: t.replace("health_system is yes", "health_system is within soon"),
        "within soon",
        "'is within' looks like",
    ),
    (
        "is within needs before and a fact",
        lambda t: t.replace("health_system is yes", "health_system is within 2 years"),
        "within 2 years",
        "'is within' looks like",
    ),
    (
        "source-version needs source",
        lambda t: t.replace("owner: Sales Ops", "owner: Sales Ops\nsource-version: 1"),
        "source-version",
        "needs a 'source' field",
    ),
    (
        "only a list takes columns",
        lambda t: t.replace("owner: Sales Ops", "owner: Sales Ops\ncolumns: [a, b]"),
        "columns:",
        "only a list takes 'columns'",
    ),
    (
        "lists must be list ids",
        lambda t: t.replace("owner: Sales Ops", "owner: Sales Ops\nlists: [Some List]"),
        "lists:",
        "not a valid list id",
    ),
    (
        "unknown kind names the choices",
        lambda t: t.replace("kind: decision rule", "kind: policy"),
        "kind:",
        "data requirement",
    ),
]


@pytest.mark.parametrize(("name", "change", "marker", "message"), CASES, ids=[c[0] for c in CASES])
def test_new_malformed_inputs_are_rejected_in_plain_language(
    name: str, change: Callable[[str], str], marker: Marker, message: str
) -> None:
    broken = change(BASE)
    with pytest.raises(RuleParseError) as caught:
        parse_rule(broken)
    err = caught.value
    assert message in err.message, f"{name}: got {err.message!r}"
    expected = next(i for i, ln in enumerate(broken.split("\n"), 1) if marker and marker in ln)
    assert err.line == expected, f"{name}: line {err.line}"


def test_a_list_cannot_have_rule_fields_or_sections() -> None:
    text = fixture("state-groups")
    with pytest.raises(RuleParseError, match="a list does not take 'uses'"):
        parse_rule(text.replace("columns:", "uses: [a]\ncolumns:"))
    with pytest.raises(RuleParseError, match="'columns' field is missing"):
        parse_rule(text.replace("columns: [license_state, address_group]\n", ""))
    with pytest.raises(RuleParseError, match="unknown section '## Rule'"):
        parse_rule(text.replace("## Values", "## Rule"))
    with pytest.raises(RuleParseError, match="a list does not take 'match'"):
        parse_rule(text.replace("columns:", "match: all\ncolumns:"))


def test_the_values_table_must_match_the_columns() -> None:
    text = (
        fixture("state-groups")
        .replace(
            "| License state | Address group |\n| --- | --- |\n| Alabama | E |",
            "| License state | Address group | Extra |\n| --- | --- | --- |\n| Alabama | E | x |",
        )
        .replace("| Arizona | A |", "| Arizona | A | x |")
        .replace("| Ohio | D |", "| Ohio | D | x |")
    )
    with pytest.raises(RuleParseError, match="Values table has 3 columns but 'columns'"):
        parse_rule(text)


def test_a_rule_still_needs_steps_and_examples_and_a_list_needs_values() -> None:
    text = fixture("required-documents")
    without_rule = text.split("## Rule")[0] + "## Examples" + text.split("## Examples")[1]
    with pytest.raises(RuleParseError, match="'Rule' section is missing"):
        parse_rule(without_rule)
    with pytest.raises(RuleParseError, match="no table"):
        parse_rule(fixture("state-groups").split("## Values")[0] + "## Values\n\n## Notes\n")
