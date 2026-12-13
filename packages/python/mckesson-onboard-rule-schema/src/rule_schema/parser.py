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
    "uses",
    "produces",
)
REQUIRED_FIELDS = ("id", "name", "kind", "owner", "version", "uses", "produces")

_FIELD_RE = re.compile(r"^(?P<k>[A-Za-z][A-Za-z_-]*):(?: (?P<v>.*))?$")
_ID_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
_HEADING_RE = re.compile(r"^## (?P<name>.+?)\s*$")
_STEP_RE = re.compile(r"^(?P<n>\d+)\. (?P<text>.+)$")
_SEPARATOR_RE = re.compile(r"^\|(\s*:?-{3,}:?\s*\|)+$")


def parse_rule(text: str) -> Rule:
    lines = text.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n").split("\n")
    header, header_lines, body_start = _parse_header(lines)
    sections = _split_sections(lines, body_start)

    what = "\n".join(sections["What It Does"][1]).strip("\n")
    if not what.strip():
        raise RuleParseError("the 'What It Does' section is empty", sections["What It Does"][0])
    statements, step_lines = _parse_steps(*sections["Rule"])
    examples = _parse_examples(*sections["Examples"])
    notes = "\n".join(sections["Notes"][1]).strip("\n")

    try:
        metadata = RuleMetadata(**header)
    except ValidationError as exc:
        err = exc.errors()[0]
        field = str(err["loc"][0]) if err["loc"] else None
        msg = str(err["msg"]).removeprefix("Value error, ")
        raise RuleParseError(
            f"'{field}' {msg}" if field else msg, header_lines.get(field or "")
        ) from exc
    if metadata.match == "first":
        _check_otherwise_is_last(statements, step_lines)
    return Rule(
        metadata=metadata,
        what_it_does=what,
        statements=statements,
        examples=examples,
        notes=notes,
    )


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

    for key in REQUIRED_FIELDS:
        if key not in raw:
            raise RuleParseError(f"the '{key}' field is missing from the header", close + 1)

    values: dict[str, Any] = {
        k: raw[k] for k in ("name", "owner", "effective", "status") if k in raw
    }
    if not _ID_RE.match(raw["id"]):
        raise RuleParseError(
            "the id must use lowercase letters, digits and single hyphens, like 'monitored-path'",
            at["id"],
        )
    values["id"] = raw["id"]
    if raw["kind"] not in KINDS:
        raise RuleParseError(
            f"kind must be one of: {', '.join(KINDS)} (but it is '{raw['kind']}')", at["kind"]
        )
    values["kind"] = raw["kind"]
    if not raw["version"].isdigit():
        raise RuleParseError("the version must be a whole number, like 1", at["version"])
    values["version"] = int(raw["version"])
    if "match" in raw:
        if raw["match"] not in ("first", "all"):
            raise RuleParseError("match must be 'first' or 'all'", at["match"])
        values["match"] = raw["match"]
    for key in ("uses", "produces"):
        values[key] = _parse_name_list(raw[key], key, at[key])
    return values, at, close + 1


def _parse_name_list(raw: str, key: str, line: int) -> list[str]:
    if not (raw.startswith("[") and raw.endswith("]")):
        raise RuleParseError(f"'{key}' must be a list in square brackets, like [a, b]", line)
    items = [i.strip() for i in raw[1:-1].split(",")]
    if items == [""]:
        raise RuleParseError(f"'{key}' must list at least one name", line)
    for item in items:
        if not _NAME_RE.match(item):
            raise RuleParseError(
                f"'{item}' in '{key}' is not a valid name; use lowercase letters, digits and "
                "underscores, like annual_spend",
                line,
            )
    if len(set(items)) != len(items):
        raise RuleParseError(f"'{key}' lists the same name twice", line)
    return items


# --- sections ----------------------------------------------------------------------------


def _split_sections(lines: list[str], start: int) -> dict[str, tuple[int, list[str]]]:
    """Map section name -> (1-based line of its heading, body lines)."""
    out: dict[str, tuple[int, list[str]]] = {}
    current: str | None = None
    last_index = -1
    for i in range(start, len(lines)):
        ln = lines[i]
        m = _HEADING_RE.match(ln)
        if m is not None:
            name = m["name"]
            if name not in SECTIONS:
                raise RuleParseError(
                    f"unknown section '## {name}'. The sections are: "
                    + ", ".join(f"'{s}'" for s in SECTIONS),
                    i + 1,
                )
            if name in out:
                raise RuleParseError(f"the '{name}' section appears twice", i + 1)
            index = SECTIONS.index(name)
            if index < last_index:
                raise RuleParseError(
                    f"the '{name}' section is in the wrong place. The order is: "
                    + ", ".join(f"'{s}'" for s in SECTIONS),
                    i + 1,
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
    for name in SECTIONS:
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


def _cells(line: str, number: int) -> list[str]:
    s = line.strip()
    if not (s.startswith("|") and s.endswith("|") and len(s) > 1):
        raise RuleParseError(
            "the Examples section holds only a table; every line must start and end with '|'",
            number,
        )
    return [c.strip() for c in s[1:-1].split("|")]


def _parse_examples(heading_line: int, body: list[str]) -> ExampleTable:
    rows = [(heading_line + 1 + i, ln) for i, ln in enumerate(body) if ln.strip()]
    if not rows:
        raise RuleParseError("the 'Examples' section has no table", heading_line)
    for (a, _), (b, _) in zip(rows, rows[1:], strict=False):
        if b != a + 1:
            raise RuleParseError("there are blank lines inside the examples table", b)
    (hline, htext), *rest = rows
    headers = _cells(htext, hline)
    if any(not h for h in headers):
        raise RuleParseError("every column in the examples table needs a name", hline)
    if not rest:
        raise RuleParseError(
            "the examples table needs a '| --- | --- |' line under the column names", hline
        )
    sline, stext = rest[0]
    if not _SEPARATOR_RE.match(stext.strip()) or len(_cells(stext, sline)) != len(headers):
        raise RuleParseError(
            f"the line under the column names must be like '{'| --- ' * len(headers)}|'", sline
        )
    body_rows: list[list[str]] = []
    for number, text in rest[1:]:
        cells = _cells(text, number)
        if len(cells) != len(headers):
            raise RuleParseError(
                f"this example row has {len(cells)} cells but the table has {len(headers)} columns",
                number,
            )
        body_rows.append(cells)
    if not body_rows:
        raise RuleParseError("the examples table needs at least one example row", sline)
    return ExampleTable(headers=headers, rows=body_rows)
