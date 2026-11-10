"""Completeness: does the rule only use facts that exist, and is everything it needs settled?

Errors: a fact or outcome the catalog does not have, a step that reads a fact the header does not
list, a step that sets an outcome the header does not list, a value that does not fit its fact
(in a step or an example cell), a list that does not exist, a lookup of a column the list lacks.
Warnings: header entries nothing uses, facts OnBoard does not collect at intake, and every value
or step that is still unconfirmed.
"""

from __future__ import annotations

import re
from typing import Protocol

from rule_schema import Action, ActionKind, Operand, Operator, Rule, Statement

from .context import ValidationContext
from .examples import column_of
from .issues import Issue


class _Report(Protocol):
    def __call__(self, message: str, section: str = "Rule") -> None: ...


_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
_WRITES = (ActionKind.SET, ActionKind.CALC, ActionKind.ADD, ActionKind.RAISE, ActionKind.LOOKUP)
_VALUE_OPERATORS = (
    Operator.IS,
    Operator.IS_NOT,
    Operator.ONE_OF,
    Operator.INCLUDES,
    Operator.ABOVE,
    Operator.AT_LEAST,
    Operator.BELOW,
    Operator.AT_MOST,
)


def _reads(step: Statement) -> list[str]:
    """Fact or outcome names a step reads."""
    names: list[str] = []
    for c in step.conditions:
        names.append(c.fact)
        if c.operator is Operator.WITHIN:
            names.append(c.operands[1].text)
    for a in step.actions:
        if a.kind is ActionKind.ASSUME:
            names.append(a.target)
        if a.lookup is not None:
            names.append(a.lookup.by)
        if a.expression is not None:
            for o in (a.expression.left, a.expression.right):
                if not o.unconfirmed and _NAME.match(o.text):
                    names.append(o.text)
    return names


def _writes(step: Statement) -> list[Action]:
    return [a for a in step.actions if a.kind in _WRITES]


def _unconfirmed(step: Statement) -> list[Operand]:
    found: list[Operand] = []
    for c in step.conditions:
        found += [o for o in c.operands if o.unconfirmed]
    for a in step.actions:
        if a.operand is not None and a.operand.unconfirmed:
            found.append(a.operand)
        if a.expression is not None:
            found += [o for o in (a.expression.left, a.expression.right) if o.unconfirmed]
    return found


def check_completeness(rule: Rule, ctx: ValidationContext) -> list[Issue]:
    rid = rule.metadata.id
    cat = ctx.catalog
    issues: list[Issue] = []

    def error(message: str, section: str = "Rule") -> None:
        issues.append(Issue("error", "completeness", message, section, rid))

    def warn(message: str, section: str = "Rule") -> None:
        issues.append(Issue("warning", "completeness", message, section, rid))

    if rule.metadata.kind == "list":
        _check_list(rule, ctx, error)
        return issues

    uses = list(rule.metadata.uses)
    produces = list(rule.metadata.produces)

    for name in uses:
        if not (cat.has_fact(name) or cat.has_outcome(name)):
            error(
                f"'{name}' in uses is not in the fact catalog. Use a fact from the catalog, or ask "
                "a developer to add it.",
                "header",
            )
        elif cat.collected(name) is False:
            warn(
                f"OnBoard does not collect '{cat.label(name) or name}' at intake, so the rule "
                "cannot rely on it being known.",
                "header",
            )
    for name in produces:
        if not cat.has_outcome(name):
            error(
                f"'{name}' in produces is not an outcome in the catalog. Use an outcome from the "
                "catalog, or ask a developer to add it.",
                "header",
            )
    for list_id in rule.metadata.lists:
        other = ctx.other_rules.get(list_id)
        if other is None or other.metadata.kind != "list":
            error(
                f"the list '{list_id}' does not exist. Create the list first, or remove it from "
                "lists.",
                "header",
            )

    read: set[str] = set()
    written: set[str] = set()
    set_so_far: set[str] = set()
    for number, step in enumerate(rule.statements, 1):
        if step.kind == "unconfirmed":
            warn(f"step {number} is still open and is not checked: {step.text}")
            continue
        for name in _reads(step):
            read.add(name)
            if name in uses or name in set_so_far:
                continue
            if cat.has_fact(name) or cat.has_outcome(name):
                error(
                    f"step {number} reads '{name}', but the header's uses does not list it. "
                    f"Add '{name}' to uses."
                )
            else:
                error(
                    f"step {number} reads '{name}', which is not in the fact catalog and not "
                    "listed in uses. Use a fact from the catalog."
                )
        for action in _writes(step):
            written.add(action.target)
            if action.target not in produces:
                error(
                    f"step {number} sets '{action.target}', but the header's produces does not "
                    f"list it. Add '{action.target}' to produces."
                )
        for action in step.actions:
            if action.kind is ActionKind.FLAG:
                written.add(action.target)
                if action.target not in produces:
                    warn(
                        f"step {number} raises the flag '{action.target}', which the header's "
                        "produces does not list."
                    )
        _check_values(number, step, ctx, error)
        _check_lookups(number, step, rule, ctx, error)
        set_so_far |= {a.target for a in _writes(step)}
        for operand in _unconfirmed(step):
            warn(f"step {number} uses the unconfirmed value [{operand.text}]. Confirm it.")

    for name in uses:
        if name not in read:
            warn(
                f"'{name}' is listed in uses, but no step reads it. Use it in a step or remove it.",
                "header",
            )
    for name in produces:
        if name not in written:
            warn(
                f"'{name}' is listed in produces, but no step sets it. Add a step or remove it.",
                "header",
            )

    _check_example_cells(rule, ctx, error)
    return issues


def _check_values(number: int, step: Statement, ctx: ValidationContext, error: _Report) -> None:
    """Every confirmed value in a step must fit the fact or outcome it is used with."""
    report = error
    for c in step.conditions:
        if c.operator not in _VALUE_OPERATORS:
            continue
        for o in c.operands:
            if o.unconfirmed:
                continue
            problem = ctx.catalog.check_value(c.fact, o.text)
            if problem:
                report(f"step {number}: {problem}")
    for a in step.actions:
        if a.operand is None or a.operand.unconfirmed:
            continue
        if a.kind in (ActionKind.SET, ActionKind.ADD, ActionKind.ASSUME):
            problem = ctx.catalog.check_value(a.target, a.operand.text)
            if problem:
                report(f"step {number}: {problem}")


def _check_lookups(
    number: int, step: Statement, rule: Rule, ctx: ValidationContext, error: _Report
) -> None:
    report = error
    for a in step.actions:
        if a.lookup is None:
            continue
        lk = a.lookup
        if lk.list_id not in rule.metadata.lists:
            report(
                f"step {number} looks up the list '{lk.list_id}', but the header's lists does not "
                f"list it. Add '{lk.list_id}' to lists."
            )
            continue
        other = ctx.other_rules.get(lk.list_id)
        if other is not None and other.metadata.kind == "list":
            if lk.column not in other.metadata.columns:
                report(
                    f"step {number} asks the list '{lk.list_id}' for '{lk.column}', but its "
                    f"columns are: {', '.join(other.metadata.columns)}."
                )


def _check_example_cells(rule: Rule, ctx: ValidationContext, error: _Report) -> None:
    """Each cell of the examples table must fit the fact or outcome its column stands for."""
    report = error
    table = rule.examples
    if table is None:
        return
    done: set[int] = set()
    for name in [*rule.metadata.uses, *rule.metadata.produces]:
        col = column_of(table.headers, name, ctx.catalog.label(name))
        if col is None or col in done:
            continue
        done.add(col)
        for r, row in enumerate(table.rows, 1):
            if not row[col].strip():
                continue  # an empty cell: the example leaves the fact unset
            problem = ctx.catalog.check_value(name, row[col])
            if problem:
                report(
                    f"example {r} ('{row[0]}'), column '{table.headers[col]}': {problem}",
                    "Examples",
                )


def _check_list(rule: Rule, ctx: ValidationContext, error: _Report) -> None:
    report = error
    cat = ctx.catalog
    for name in rule.metadata.columns:
        if not (cat.has_fact(name) or cat.has_outcome(name)):
            report(
                f"the column '{name}' is not in the fact catalog. Use a fact or outcome from the "
                "catalog, or ask a developer to add it.",
                "header",
            )
    table = rule.values
    if table is None:
        return
    for i, name in enumerate(rule.metadata.columns):
        for r, row in enumerate(table.rows, 1):
            if not row[i].strip():
                continue
            problem = cat.check_value(name, row[i])
            if problem:
                report(f"row {r} ('{row[0]}'), column '{table.headers[i]}': {problem}", "Values")
