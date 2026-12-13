"""Syntax: is the rule written in the rule format (WI-5 grammar)? Reuses the shared parser."""

from __future__ import annotations

import re

from rule_schema import Rule, RuleParseError, parse_rule

from .issues import Issue

_HEADING = re.compile(r"^## (?P<name>.+?)\s*$")
_ID = re.compile(r"^id:\s*(?P<id>\S+)", re.MULTILINE)


def _section_at(text: str, line: int | None) -> str:
    """The section a 1-based line belongs to ("header" before the first `##` heading)."""
    if line is None:
        return "header"
    section = "header"
    for number, ln in enumerate(text.replace("\r\n", "\n").split("\n"), 1):
        if number > line:
            break
        m = _HEADING.match(ln)
        if m:
            section = m["name"]
    return section


def _rule_id(text: str) -> str:
    m = _ID.search(text)
    return m["id"] if m else ""


def check_syntax(text: str) -> tuple[Rule | None, list[Issue]]:
    """Parse `text`. Returns the rule (None when it cannot be read) and any syntax issues."""
    try:
        return parse_rule(text), []
    except RuleParseError as exc:
        message = exc.message if exc.line is None else f"line {exc.line}: {exc.message}"
        return None, [
            Issue(
                "error",
                "syntax",
                message,
                section=_section_at(text, exc.line),
                rule_id=_rule_id(text),
            )
        ]
