"""Quality: edge cases and coverage. Every finding is a warning: the rule can still be submitted.

- no `Otherwise` for an outcome (a case that matches no step gets no value)
- a number threshold with no example on the line, or examples only on one side
- an outcome value that no example shows
- fewer than three examples, repeated example names, empty Notes

Example columns are matched to facts and outcomes by name or by catalog label.
"""

from __future__ import annotations

from collections.abc import Callable

from rule_schema import ActionKind, Condition, ExampleTable, Operator, Rule

from .context import ValidationContext
from .issues import Issue
from .numbers import parse_number

_THRESHOLD_OPERATORS = (Operator.ABOVE, Operator.AT_LEAST, Operator.BELOW, Operator.AT_MOST)
MIN_EXAMPLES = 3
WarnFn = Callable[[str, str], None]


def _column(table: ExampleTable, name: str, label: str | None) -> int | None:
    """Index of the example column that stands for `name`, matched by name or label."""
    wanted = {name.lower(), name.replace("_", " ").lower()}
    if label:
        wanted.add(label.lower())
    for i, header in enumerate(table.headers):
        if header.strip().lower() in wanted:
            return i
    return None


def check_quality(rule: Rule, ctx: ValidationContext) -> list[Issue]:
    rid = rule.metadata.id
    table = rule.examples
    issues: list[Issue] = []

    def warn(message: str, section: str) -> None:
        issues.append(Issue("warning", "quality", message, section, rid))

    # 1. A fallback for every outcome the steps set.
    if rule.metadata.match == "first":
        by_if: set[str] = set()
        by_otherwise: set[str] = set()
        for step in rule.statements:
            for a in step.actions:
                if a.kind is not ActionKind.SET:
                    continue
                if step.kind == "if":
                    by_if.add(a.target)
                elif step.kind == "otherwise":
                    by_otherwise.add(a.target)
        for target in sorted(by_if - by_otherwise):
            warn(
                f"no 'Otherwise' step sets '{target}', so a case that matches none of the steps "
                f"gets no value. End the steps with 'Otherwise, set {target} to ...'.",
                "Rule",
            )

    # 2. Number thresholds: an example on the line, and examples on both sides of it.
    seen: set[tuple[str, float]] = set()
    for step in rule.statements:
        for c in step.conditions:
            _check_threshold(c, ctx, table, seen, warn)

    # 3. Outcome values that no example shows. Only checked where the example column uses the
    #    same words as the steps; a column written in prose ("Enhanced documentation") cannot be
    #    compared with `yes`, so it is skipped rather than flagged.
    values: dict[str, dict[str, str]] = {}  # outcome -> {lowercase value: value as written}
    for step in rule.statements:
        for a in step.actions:
            if a.kind is ActionKind.SET and a.operand is not None and not a.operand.unconfirmed:
                values.setdefault(a.target, {}).setdefault(
                    a.operand.text.strip().lower(), a.operand.text.strip()
                )
    for target, wanted in sorted(values.items()):
        col = _column(table, target, ctx.catalog.label(target))
        if col is None:
            continue
        cells = {row[col].strip().lower() for row in table.rows}
        if not cells & wanted.keys():
            continue
        for lowered, written in wanted.items():
            if lowered not in cells:
                warn(
                    f"no example shows '{target}' being '{written}'. Add an example that ends "
                    "with that result.",
                    "Examples",
                )

    # 4. Number and naming of examples; notes.
    if len(table.rows) < MIN_EXAMPLES:
        warn(
            f"the rule has {len(table.rows)} example(s); give at least {MIN_EXAMPLES}, including "
            "the edge cases (exactly on the line, just over, no match).",
            "Examples",
        )
    names = [row[0].strip().lower() for row in table.rows]
    for name in sorted({n for n in names if names.count(n) > 1}):
        warn(f"two examples are both named '{name}'. Give each a distinct name.", "Examples")
    if not rule.notes.strip():
        warn("the Notes section is empty. Record the source and any assumptions.", "Notes")
    return issues


def _check_threshold(
    c: Condition,
    ctx: ValidationContext,
    table: ExampleTable,
    seen: set[tuple[str, float]],
    warn: WarnFn,
) -> None:
    if c.operator not in _THRESHOLD_OPERATORS or c.operands[0].unconfirmed:
        return
    line = parse_number(c.operands[0].text)
    if line is None or (c.fact, line) in seen:
        return
    seen.add((c.fact, line))
    label = ctx.catalog.label(c.fact)
    col = _column(table, c.fact, label)
    shown_as = c.operands[0].text.strip()
    if col is None:
        warn(
            f"the examples have no column for '{label or c.fact}', so the line at {shown_as} "
            "cannot be checked. Add a column for it.",
            "Examples",
        )
        return
    values = [v for v in (parse_number(row[col]) for row in table.rows) if v is not None]
    if line not in values:
        warn(
            f"no example has {label or c.fact} exactly {shown_as}. Add one on the line.",
            "Examples",
        )
    if not (any(v < line for v in values) and any(v > line for v in values)):
        warn(
            f"the examples for {label or c.fact} do not go both below and above {shown_as}. "
            "Add one on each side.",
            "Examples",
        )
