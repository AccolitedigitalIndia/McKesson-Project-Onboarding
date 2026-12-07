"""`Rule` -> canonical markdown text. The inverse of `parse_rule`.

The output is canonical: one spelling for every rule, so `write_rule(parse_rule(text))` is
stable and `parse_rule(write_rule(rule)) == rule`.
"""

from __future__ import annotations

from .models import ExampleTable, Rule
from .statements import render_statement


def _table(t: ExampleTable) -> list[str]:
    def row(cells: list[str]) -> str:
        return "| " + " | ".join(cells) + " |"

    return [row(t.headers), row(["---"] * len(t.headers)), *(row(r) for r in t.rows)]


def write_rule(rule: Rule) -> str:
    m = rule.metadata
    header = [
        "---",
        f"id: {m.id}",
        f"name: {m.name}",
        f"kind: {m.kind}",
        f"owner: {m.owner}",
        f"version: {m.version}",
    ]
    if m.effective is not None:
        header.append(f"effective: {m.effective}")
    if m.status is not None:
        header.append(f"status: {m.status}")
    if m.match != "first":
        header.append(f"match: {m.match}")
    header += [f"uses: [{', '.join(m.uses)}]", f"produces: [{', '.join(m.produces)}]", "---"]

    steps = [f"{i}. {render_statement(s)}" for i, s in enumerate(rule.statements, 1)]
    blocks = [
        "\n".join(header),
        "## What It Does\n\n" + rule.what_it_does,
        "## Rule\n\n" + "\n".join(steps),
        "## Examples\n\n" + "\n".join(_table(rule.examples)),
        "## Notes" + (f"\n\n{rule.notes}" if rule.notes else ""),
    ]
    return "\n\n".join(blocks) + "\n"
