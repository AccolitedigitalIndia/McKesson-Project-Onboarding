"""Deterministic parser: rule markdown text -> `Rule`. Pure: no I/O, no clock, no randomness.

It raises `RuleParseError` (plain language, with a line number where one applies) at the
first thing it cannot read. See GRAMMAR.md.
"""

from __future__ import annotations

import re
from typing import Any, get_args

from pydantic import ValidationError

from .errors import RuleParseError
from .models import ActionKind, ExampleTable, Kind, Rule, RuleMetadata, Statement
from .statements import parse_statement

SECTIONS = ("What It Does", "Rule", "Examples", "Notes")
LIST_SECTIONS = ("What It Does", "Values", "Notes")
KINDS: tuple[str, ...] = get_args(Kind)
HEADER_FIELDS = (
    "id",
    "name",
    "kind",
    "owner",
    "version",
    "effective",
    "status",
    "match",
    "source",
    "source-version",
    "uses",
    "produces",
    "lists",
    "columns",
)
BASE_REQUIRED = ("id", "name", "kind", "owner", "version")
RULE_REQUIRED = ("uses", "produces")
LIST_REQUIRED = ("columns",)
LIST_FORBIDDEN = ("uses", "produces", "lists", "match")

_FIELD_RE = re.compile(r"^(?P<k>[A-Za-z][A-Za-z_-]*):(?: (?P<v>.*))?$")
_ID_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_HEADING_RE = re.compile(r"^## (?P<name>.+?)\s*$")
_STEP_RE = re.compile(r"^(?P<n>\d+)\. (?P<text>.+)$")
_SEPARATOR_RE = re.compile(r"^\|(\s*:?-{3,}:?\s*\|)+$")


def parse_rule(text: str) -> Rule:
    lines = text.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    header, header_lines, body_start = _parse_header(lines)
    is_list = header["kind"] == "list"
    sections = _split_sections(lines, body_start, LIST_SECTIONS if is_list else SECTIONS)

    what = "\n".join(sections["What It Does"][1]).strip("\n")
    if not what.strip():
        raise RuleParseError("the 'What It Does' section is empty", sections["What It Does"][0])
    notes = "\n".join(sections["Notes"][1]).strip("\n")

    if is_list:
        values_line = sections["Values"][0]
        values = _parse_table(*sections["Values"], name="Values")
        if len(values.headers) != len(header["columns"]):
            raise RuleParseError(
                f"the Values table has {len(values.headers)} columns but 'columns' in the header "
                f"names {len(header['columns'])}",
                values_line,
            )
        return _build(header, header_lines, what_it_does=what, values=values, notes=notes)

    statements, step_lines = _parse_steps(*sections["Rule"])
    examples = _parse_table(*sections["Examples"], name="Examples")
    rule = _build(
        header,
        header_lines,
        what_it_does=what,
        statements=statements,
        examples=examples,
        notes=notes,
    )
    if rule.metadata.match == "first":
        for st, line in zip(statements, step_lines, strict=True):
            if st.kind == "always":
                raise RuleParseError(
                    "an 'Always' step needs 'match: all' in the header. With the default "
                    "'first' match, use 'Otherwise' for a default.",
                    line,
                )
        _check_otherwise_is_last(statements, step_lines)
    return rule


def _build(header: dict[str, Any], header_lines: dict[str, int], **parts: Any) -> Rule:
    try:
        metadata = RuleMetadata(**header)
    except ValidationError as exc:
        err = exc.errors()[0]
        field = str(err["loc"][0]) if err["loc"] else None
        msg = str(err["msg"]).removeprefix("Value error, ")
        raise RuleParseError(
            f"'{field}' {msg}" if field else msg, header_lines.get(field or "")
        ) from exc
    try:
        return Rule(metadata=metadata, **parts)
    except ValidationError as exc:
        raise RuleParseError(str(exc.errors()[0]["msg"]).removeprefix("Value error, ")) from exc


# --- header ------------------------------------------------------------------------------


def _parse_header(lines: list[str]) -> tuple[dict[str, Any], dict[str, int], int]:
    first = next((i for i, ln in enumerate(lines) if ln.strip()), None)
    if first is None or lines[first].strip() != "---":
        raise RuleParseError(
            "a rule file must start with a header between two '---' lines",
            (first or 0) + 1,
        )
    close = next((i for i in range(first + 1, len(lines)) if lines[i].strip() == "---"), None)
    if close is None:
        raise RuleParseError("the header is not closed with a second '---' line", first + 1)

    raw: dict[str, str] = {}
    at: dict[str, int] = {}
    for i in range(first + 1, close):
        ln = lines[i]
        if not ln.strip():
            continue
        m = _FIELD_RE.match(ln.rstrip())
        if m is None:
            raise RuleParseError("header lines must look like 'name: value' (one per line)", i + 1)
        key = m["k"]
        if key not in HEADER_FIELDS:
            raise RuleParseError(
                f"unknown header field '{key}'. The fields are: {', '.join(HEADER_FIELDS)}", i + 1
            )
        if key in raw:
            raise RuleParseError(f"the header field '{key}' appears twice", i + 1)
        value = (m["v"] or "").strip()
        if not value:
            raise RuleParseError(f"the header field '{key}' has no value", i + 1)
        raw[key], at[key] = value, i + 1

    for key in BASE_REQUIRED:
        if key not in raw:
            raise RuleParseError(f"the '{key}' field is missing from the header", close + 1)
    if raw["kind"] not in KINDS:
        raise RuleParseError(
            f"kind must be one of: {', '.join(KINDS)} (but it is '{raw['kind']}')", at["kind"]
        )
    is_list = raw["kind"] == "list"
    for key in LIST_REQUIRED if is_list else RULE_REQUIRED:
        if key not in raw:
            raise RuleParseError(f"the '{key}' field is missing from the header", close + 1)
    for key in LIST_FORBIDDEN if is_list else ("columns",):
        if key in raw:
            raise RuleParseError(
                f"a list does not take '{key}'" if is_list else "only a list takes 'columns'",
                at[key],
            )
    if "source-version" in raw and "source" not in raw:
        raise RuleParseError("'source-version' needs a 'source' field", at["source-version"])

    values: dict[str, Any] = {
        k: raw[k] for k in ("name", "owner", "effective", "status", "source") if k in raw
    }
    if "source-version" in raw:
        values["source_version"] = raw["source-version"]
    if not _ID_RE.match(raw["id"]):
        raise RuleParseError(
            "the id must use lowercase letters, digits and single hyphens, like 'monitored-path'",
            at["id"],
        )
    values["id"] = raw["id"]
    values["kind"] = raw["kind"]
    if not raw["version"].isdigit():
        raise RuleParseError("the version must be a whole number, like 1", at["version"])
    values["version"] = int(raw["version"])
    if "match" in raw:
        if raw["match"] not in ("first", "all"):
            raise RuleParseError("match must be 'first' or 'all'", at["match"])
        values["match"] = raw["match"]
    for key in ("uses", "produces", "columns"):
        if key in raw:
            values[key] = _parse_name_list(raw[key], key, at[key], _NAME_RE, "name")
    if "lists" in raw:
        values["lists"] = _parse_name_list(raw["lists"], "lists", at["lists"], _ID_RE, "list id")
    return values, at, close + 1


def _parse_name_list(
    raw: str, key: str, line: int, pattern: re.Pattern[str], what: str
) -> list[str]:
    if not (raw.startswith("[") and raw.endswith("]")):
        raise RuleParseError(f"'{key}' must be a list in square brackets, like [a, b]", line)
    items = [i.strip() for i in raw[1:-1].split(",")]
    if items == [""]:
        raise RuleParseError(f"'{key}' must list at least one name", line)
    for item in items:
        if not pattern.match(item):
            hint = (
                "lowercase letters, digits and underscores, like annual_spend"
                if pattern is _NAME_RE
                else "lowercase letters, digits and single hyphens, like state-address-groups"
            )
            raise RuleParseError(f"'{item}' in '{key}' is not a valid {what}; use {hint}", line)
    if len(set(items)) != len(items):
        raise RuleParseError(f"'{key}' lists the same name twice", line)
    return items


# --- sections ----------------------------------------------------------------------------


def _split_sections(
    lines: list[str], start: int, sections: tuple[str, ...]
) -> dict[str, tuple[int, list[str]]]:
    """Map section name -> (1-based line of its heading, body lines)."""
    out: dict[str, tuple[int, list[str]]] = {}
    current: str | None = None
    last_index = -1
    names = ", ".join(f"'{s}'" for s in sections)
    for i in range(start, len(lines)):
        ln = lines[i]
        m = _HEADING_RE.match(ln)
        if m is not None:
            name = m["name"]
            if name not in sections:
                raise RuleParseError(
                    f"unknown section '## {name}'. The sections are: {names}", i + 1
                )
            if name in out:
                raise RuleParseError(f"the '{name}' section appears twice", i + 1)
            index = sections.index(name)
            if index < last_index:
                raise RuleParseError(
                    f"the '{name}' section is in the wrong place. The order is: {names}", i + 1
                )
            last_index = index
            current = name
            out[name] = (i + 1, [])
        elif current is None:
            if ln.strip():
                raise RuleParseError(
                    "there is text between the header and the first '##' section", i + 1
                )
        else:
            out[current][1].append(ln)
    for name in sections:
        if name not in out:
            raise RuleParseError(f"the '{name}' section is missing")
    return out


def _parse_steps(heading_line: int, body: list[str]) -> tuple[list[Statement], list[int]]:
    statements: list[Statement] = []
    at: list[int] = []
    for offset, ln in enumerate(body):
        if not ln.strip():
            continue
        line = heading_line + 1 + offset
        m = _STEP_RE.match(ln.rstrip())
        if m is None:
            raise RuleParseError(
                "each step must be numbered and on one line, like '1. If ..., then ...'", line
            )
        if int(m["n"]) != len(statements) + 1:
            raise RuleParseError(
                f"steps must be numbered 1, 2, 3 in order; expected {len(statements) + 1} "
                f"but found {m['n']}",
                line,
            )
        statements.append(parse_statement(m["text"], line))
        at.append(line)
    if not statements:
        raise RuleParseError("the 'Rule' section has no steps", heading_line)
    return statements, at


def _check_otherwise_is_last(statements: list[Statement], at: list[int]) -> None:
    """With 'first match' every outcome gets at most one 'Otherwise', and it comes last."""
    closed: set[str] = set()
    for st, line in zip(statements, at, strict=True):
        sets = {a.target for a in st.actions if a.kind in (ActionKind.SET, ActionKind.CALC)}
        if st.kind == "otherwise":
            for t in sorted(sets & closed):
                raise RuleParseError(
                    f"'{t}' already has an 'Otherwise' step above; use only one per outcome", line
                )
            closed |= sets
        else:
            for t in sorted(sets & closed):
                raise RuleParseError(
                    f"this step sets '{t}' after its 'Otherwise' step; 'Otherwise' must be the "
                    f"last step for '{t}'",
                    line,
                )


def _cells(line: str, number: int, name: str) -> list[str]:
    s = line.strip()
    if not (s.startswith("|") and s.endswith("|") and len(s) > 1):
        raise RuleParseError(
            f"the {name} section holds only a table; every line must start and end with '|'",
            number,
        )
    return [c.strip() for c in s[1:-1].split("|")]


def _parse_table(heading_line: int, body: list[str], *, name: str) -> ExampleTable:
    """The Examples table of a rule or the Values table of a list."""
    noun = "examples table" if name == "Examples" else "values table"
    row_noun = "example row" if name == "Examples" else "row"
    rows = [(heading_line + 1 + i, ln) for i, ln in enumerate(body) if ln.strip()]
    if not rows:
        raise RuleParseError(f"the '{name}' section has no table", heading_line)
    for (a, _), (b, _) in zip(rows, rows[1:], strict=False):
        if b != a + 1:
            raise RuleParseError(f"there are blank lines inside the {noun}", b)
    (hline, htext), *rest = rows
    headers = _cells(htext, hline, name)
    if any(not h for h in headers):
        raise RuleParseError(f"every column in the {noun} needs a name", hline)
    if not rest:
        raise RuleParseError(
            f"the {noun} needs a '| --- | --- |' line under the column names", hline
        )
    sline, stext = rest[0]
    if not _SEPARATOR_RE.match(stext.strip()) or len(_cells(stext, sline, name)) != len(headers):
        raise RuleParseError(
            f"the line under the column names must be like '{'| --- ' * len(headers)}|'", sline
        )
    body_rows: list[list[str]] = []
    for number, text in rest[1:]:
        cells = _cells(text, number, name)
        if len(cells) != len(headers):
            raise RuleParseError(
                f"this {row_noun} has {len(cells)} cells but the table has {len(headers)} columns",
                number,
            )
        body_rows.append(cells)
    if not body_rows:
        raise RuleParseError(f"the {noun} needs at least one {row_noun}", sline)
    return ExampleTable(headers=headers, rows=body_rows)
