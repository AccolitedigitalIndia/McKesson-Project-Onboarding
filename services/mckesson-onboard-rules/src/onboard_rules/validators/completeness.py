"""Completeness: does the rule only use facts that exist, and is everything it needs settled?

Errors: a fact or outcome the catalog does not have, a step that reads a fact the header does not
list, a step that sets an outcome the header does not list.
Warnings: header entries nothing uses, and every value or step that is still unconfirmed.
"""

from __future__ import annotations

import re

from rule_schema import Action, ActionKind, Operand, Rule, Statement

from .context import ValidationContext
from .issues import Issue

_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
_WRITES = (ActionKind.SET, ActionKind.CALC, ActionKind.ADD, ActionKind.RAISE)


def _reads(step: Statement) -> list[str]:
    """Fact or outcome names a step reads."""
    names = [c.fact for c in step.conditions]
    for a in step.actions:
        if a.kind is ActionKind.ASSUME:
            names.append(a.target)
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
    uses = list(rule.metadata.uses)
    produces = list(rule.metadata.produces)
    issues: list[Issue] = []

    def error(message: str, section: str = "Rule") -> None:
        issues.append(Issue("error", "completeness", message, section, rid))

    def warn(message: str, section: str = "Rule") -> None:
        issues.append(Issue("warning", "completeness", message, section, rid))

    for name in uses:
        if not (cat.has_fact(name) or cat.has_outcome(name)):
            error(
                f"'{name}' in uses is not in the fact catalog. Use a fact from the catalog, or ask "
                "a developer to add it.",
                "header",
            )
    for name in produces:
        if not cat.has_outcome(name):
            error(
                f"'{name}' in produces is not an outcome in the catalog. Use an outcome from the "
                "catalog, or ask a developer to add it.",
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
    return issues
