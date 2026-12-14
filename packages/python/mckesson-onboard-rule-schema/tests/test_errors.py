"""Malformed input is rejected with a plain-language message and a line number where one applies."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from rule_schema import RuleParseError, parse_rule

from .test_parser import BASE


def line_of(text: str, marker: str | tuple[str, int]) -> int:
    """1-based line number the error must point at.

    `marker` is text to find (first matching line, or the n-th for `(text, n)`), or "@close" for
    the line that closes the header.
    """
    lines = text.split("\n")
    if marker == "@close":
        return [i for i, ln in enumerate(lines, 1) if ln.strip() == "---"][1]
    needle, nth = (marker, 1) if isinstance(marker, str) else marker
    return [i for i, ln in enumerate(lines, 1) if needle in ln][nth - 1]


def swap(old: str, new: str) -> Callable[[str], str]:
    def f(text: str) -> str:
        assert old in text
        return text.replace(old, new, 1)

    return f


# (name, change to the valid rule, marker of the line the error must point at or None, message part)
Marker = str | tuple[str, int] | None
CASES: list[tuple[str, Callable[[str], str], Marker, str]] = [
    (
        "no header",
        lambda t: t.split("---\n\n", 1)[1],
        "## What It Does",
        "must start with a header",
    ),
    ("header never closed", swap("produces: [path]\n---", "produces: [path]"), "---", "not closed"),
    ("missing owner", swap("owner: Sales Ops\n", ""), "@close", "'owner' field is missing"),
    (
        "unknown header field",
        swap("owner: Sales Ops", "owner: Sales Ops\ncolour: red"),
        "colour",
        "unknown header field 'colour'",
    ),
    (
        "duplicate header field",
        swap("owner: Sales Ops", "owner: Sales Ops\nowner: Ops"),
        "owner: Ops",
        "appears twice",
    ),
    (
        "header line without a colon",
        swap("owner: Sales Ops", "owner Sales Ops"),
        "owner Sales",
        "'name: value'",
    ),
    ("empty header value", swap("owner: Sales Ops", "owner:"), "owner:", "has no value"),
    ("bad kind", swap("kind: decision rule", "kind: policy"), "kind:", "kind must be one of"),
    (
        "bad id",
        swap("id: monitored-path", "id: Monitored Path"),
        "id:",
        "the id must use lowercase",
    ),
    ("version is not a number", swap("version: 3", "version: three"), "version:", "whole number"),
    ("version is zero", swap("version: 3", "version: 0"), "version:", "1 or more"),
    (
        "effective is not a date",
        swap("effective: 2026-12-01", "effective: soon"),
        "effective:",
        "date like 2026-12-01",
    ),
    (
        "uses is not a list",
        swap("uses: [health_system, annual_spend]", "uses: health_system"),
        "uses:",
        "square brackets",
    ),
    (
        "uses has a bad name",
        swap("[health_system, annual_spend]", "[Health System]"),
        "uses:",
        "not a valid name",
    ),
    (
        "produces is empty",
        swap("produces: [path]", "produces: []"),
        "produces:",
        "at least one name",
    ),
    (
        "match is unknown",
        swap("kind: decision rule", "kind: decision rule\nmatch: some"),
        "match:",
        "'first' or 'all'",
    ),
    (
        "text before the first section",
        swap("## What It Does", "Hello\n\n## What It Does"),
        "Hello",
        "text between the header",
    ),
    ("unknown section", swap("## Notes", "## Why it matters"), "## Why", "unknown section"),
    (
        "section twice",
        swap("## Notes", "## Rule\n\n1. Otherwise, flag z.\n\n## Notes"),
        ("## Rule", 2),
        "appears twice",
    ),
    (
        "sections out of order",
        swap("## Rule", "## Examples\n\n| a |\n| --- |\n| b |\n\n## Rule"),
        "## Rule",
        "wrong place",
    ),
    (
        "missing Rule section",
        lambda t: (
            t.replace("## Rule", "## Rule\n").split("## Rule")[0]
            + "## Examples"
            + t.split("## Examples")[1]
        ),
        None,
        "'Rule' section is missing",
    ),
    (
        "What It Does is empty",
        swap("Decides the path.", ""),
        "## What It Does",
        "'What It Does' section is empty",
    ),
    (
        "step is not numbered",
        swap("1. If health_system", "If health_system"),
        "If health_system",
        "must be numbered",
    ),
    (
        "step numbers skip",
        swap("2. If annual_spend", "3. If annual_spend"),
        "3. If annual_spend",
        "expected 2 but found 3",
    ),
    (
        "no steps",
        lambda t: t.split("## Rule")[0] + "## Rule\n\n## Examples" + t.split("## Examples")[1],
        "## Rule",
        "has no steps",
    ),
    (
        "condition cannot be read",
        swap("health_system is yes", "health_system equals yes"),
        "equals",
        "cannot read this condition",
    ),
    (
        "fact name has capitals",
        swap("health_system is yes", "Health is yes"),
        "Health is",
        "cannot read this condition",
    ),
    ("step has no then", swap("is yes, then set", "is yes, set"), "is yes, set", "', then'"),
    (
        "step has no action",
        swap("is yes, then set path to monitored.", "is yes, then ."),
        "is yes, then .",
        "', then'",
    ),
    (
        "action cannot be read",
        swap("set path to monitored.", "path becomes monitored."),
        "path becomes",
        "cannot read this action",
    ),
    (
        "step has no full stop",
        swap("set path to monitored.\n2.", "set path to monitored\n2."),
        "set path to monitored",
        "full stop",
    ),
    (
        "and mixed with or",
        swap("health_system is yes,", "health_system is yes and a is no or b is no,"),
        "a is no or",
        "cannot mix 'and' with 'or'",
    ),
    (
        "one_of needs a list",
        swap("health_system is yes", "health_system is one of x"),
        "is one of",
        "list in square brackets",
    ),
    (
        "not stated takes no value",
        swap("health_system is yes", "health_system is not stated now"),
        "not stated",
        "does not take a value",
    ),
    ("bracket never closed", swap("above $20,000,000", "above [T1"), "[T1", "not closed"),
    ("stray closing bracket", swap("above $20,000,000", "above T1]"), "T1]", "no matching"),
    ("nested brackets", swap("above $20,000,000", "above [a [b]]"), "[a [b]]", "cannot be nested"),
    ("quote never closed", swap("above $20,000,000", 'above "x'), '"x', "quote is not closed"),
    (
        "plus and minus together",
        swap("set path to automated", "set path to a plus b minus c"),
        "plus b minus",
        "not both",
    ),
    (
        "step does not start with If or Otherwise",
        swap("3. Otherwise, set path to automated.", "3. Else set path to automated."),
        "Else",
        "does not start with",
    ),
    (
        "two Otherwise for one outcome",
        swap(
            "3. Otherwise, set path to automated.",
            "3. Otherwise, set path to automated.\n4. Otherwise, set path to manual.",
        ),
        "4. Otherwise",
        "already has an 'Otherwise'",
    ),
    (
        "step after Otherwise",
        swap(
            "3. Otherwise, set path to automated.",
            "3. Otherwise, set path to automated.\n4. If a is yes, then set path to x.",
        ),
        "4. If a is yes",
        "'Otherwise' must be the last step",
    ),
    (
        "no table",
        swap(
            "| Example | Health system | Spend | Path |\n"
            "| --- | --- | --- | --- |\n"
            "| Small clinic | No | $2,000,000 | automated |",
            "",
        ),
        "## Examples",
        "has no table",
    ),
    (
        "text instead of a table",
        swap("| Example | Health system | Spend | Path |", "Some words"),
        "Some words",
        "holds only a table",
    ),
    (
        "no separator line",
        swap("| --- | --- | --- | --- |\n", ""),
        "Small clinic",
        "line under the column names",
    ),
    (
        "wrong separator",
        swap("| --- | --- | --- | --- |", "| --- | --- |"),
        "| --- | --- |",
        "line under the column names",
    ),
    (
        "row has too few cells",
        swap("| Small clinic | No | $2,000,000 | automated |", "| Small clinic | No |"),
        "Small clinic",
        "has 2 cells but the table has 4 columns",
    ),
    (
        "no example rows",
        swap("| Small clinic | No | $2,000,000 | automated |\n", ""),
        "| --- |",
        "at least one example row",
    ),
    (
        "blank line inside the table",
        swap("| --- | --- | --- | --- |\n", "| --- | --- | --- | --- |\n\n"),
        "Small clinic",
        "blank lines inside",
    ),
    (
        "empty column name",
        swap("| Example | Health system |", "| Example |  |"),
        "| Example |",
        "needs a name",
    ),
]


@pytest.mark.parametrize(("name", "change", "marker", "message"), CASES, ids=[c[0] for c in CASES])
def test_malformed_rules_are_rejected_in_plain_language(
    name: str, change: Callable[[str], str], marker: Marker, message: str
) -> None:
    broken = change(BASE)
    with pytest.raises(RuleParseError) as caught:
        parse_rule(broken)
    err = caught.value
    assert message in err.message, f"{name}: got {err.message!r}"
    if marker is None:
        assert err.line is None and not str(err).startswith("line ")
    else:
        assert err.line == line_of(broken, marker), f"{name}: line {err.line}"
        assert str(err) == f"line {err.line}: {err.message}"


def test_the_error_is_a_value_error_and_never_a_stack_of_internals() -> None:
    with pytest.raises(ValueError):
        parse_rule("not a rule at all")
    with pytest.raises(RuleParseError, match="must start with a header"):
        parse_rule("")
