"""Conflicts: can this rule disagree with itself or with another rule?

Two steps conflict when they set the same outcome, can both apply to the same case, and set it to
different values. "Can both apply" is decided from the conditions: for every fact both steps
constrain, the allowed values (a number range, or a set of words) must overlap.

- Within a rule: two steps with identical conditions that set an outcome differently.
- Across rules: overlapping conditions and different values is an error; the same value is a
  warning (one step is redundant); when a value is unconfirmed the check says it cannot tell.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Literal

from rule_schema import ActionKind, Condition, Operand, Operator, Rule, Statement
from rule_schema.statements import render_statement

from .context import ValidationContext
from .issues import Issue
from .numbers import parse_number

ABSENT = "<absent>"
Overlap = Literal["disjoint", "overlap", "unknown"]
Verdict = Literal["conflict", "same", "unknown"]


@dataclass(frozen=True)
class Num:
    """A number range, minus a few excluded points."""

    lo: float = -math.inf
    lo_inc: bool = True
    hi: float = math.inf
    hi_inc: bool = True
    excluded: frozenset[float] = field(default_factory=frozenset)


@dataclass(frozen=True)
class Cat:
    """A set of words: only `allowed` (None = any) and never `forbidden`."""

    allowed: frozenset[str] | None = None
    forbidden: frozenset[str] = field(default_factory=frozenset)


@dataclass(frozen=True)
class Opaque:
    """A constraint that cannot be compared (an unconfirmed value, or numbers against words)."""

    text: str


Constraint = Num | Cat | Opaque


def constraint_of(c: Condition) -> Constraint:
    op = c.operator
    if op in (Operator.NOT_STATED, Operator.EMPTY):
        return Cat(allowed=frozenset({ABSENT}))
    if op is Operator.NOT_EMPTY:
        return Cat(forbidden=frozenset({ABSENT}))
    if op is Operator.INCLUDES:
        return Cat()  # a multi-valued fact can include several things at once
    texts = [o.text.strip() for o in c.operands]
    if any(o.unconfirmed for o in c.operands):
        return Opaque(", ".join(texts))
    if op in (Operator.ABOVE, Operator.AT_LEAST, Operator.BELOW, Operator.AT_MOST):
        n = parse_number(texts[0])
        if n is None:
            return Opaque(texts[0])
        if op is Operator.ABOVE:
            return Num(lo=n, lo_inc=False)
        if op is Operator.AT_LEAST:
            return Num(lo=n)
        if op is Operator.BELOW:
            return Num(hi=n, hi_inc=False)
        return Num(hi=n)
    if op in (Operator.IS, Operator.IS_NOT):
        n = parse_number(texts[0])
        if n is not None:
            return Num(lo=n, hi=n) if op is Operator.IS else Num(excluded=frozenset({n}))
        word = texts[0].lower()
        if op is Operator.IS:
            return Cat(allowed=frozenset({word}))
        return Cat(forbidden=frozenset({word}))
    return Cat(allowed=frozenset(t.lower() for t in texts))  # is one of


def intersect(a: Constraint, b: Constraint) -> Constraint | None:
    """The values both constraints allow, or None when there are none."""
    if isinstance(a, Opaque) or isinstance(b, Opaque):
        return Opaque("unconfirmed")
    if isinstance(a, Num) and isinstance(b, Num):
        if a.lo > b.lo:
            lo, lo_inc = a.lo, a.lo_inc
        elif a.lo < b.lo:
            lo, lo_inc = b.lo, b.lo_inc
        else:
            lo, lo_inc = a.lo, a.lo_inc and b.lo_inc
        if a.hi < b.hi:
            hi, hi_inc = a.hi, a.hi_inc
        elif a.hi > b.hi:
            hi, hi_inc = b.hi, b.hi_inc
        else:
            hi, hi_inc = a.hi, a.hi_inc and b.hi_inc
        excluded = a.excluded | b.excluded
        if lo > hi or (lo == hi and (not (lo_inc and hi_inc) or lo in excluded)):
            return None
        return Num(lo, lo_inc, hi, hi_inc, excluded)
    if isinstance(a, Cat) and isinstance(b, Cat):
        forbidden = a.forbidden | b.forbidden
        if a.allowed is None and b.allowed is None:
            return Cat(None, forbidden)
        if a.allowed is None:
            allowed = b.allowed
        elif b.allowed is None:
            allowed = a.allowed
        else:
            allowed = a.allowed & b.allowed
        assert allowed is not None
        allowed = allowed - forbidden
        return Cat(allowed, forbidden) if allowed else None
    return Opaque("numbers against words")


Conditions = dict[str, Constraint]


def _and(conditions: list[Condition]) -> Conditions | None:
    """All conditions together, per fact. None when they contradict each other."""
    out: Conditions = {}
    for c in conditions:
        k = constraint_of(c)
        if c.fact in out:
            merged = intersect(out[c.fact], k)
            if merged is None:
                return None
            out[c.fact] = merged
        else:
            out[c.fact] = k
    return out


def alternatives(step: Statement) -> list[Conditions]:
    """The ways a step's conditions can hold: one for `and`, one per condition for `or`."""
    if step.join == "and":
        one = _and(step.conditions)
        return [] if one is None else [one]
    return [{c.fact: constraint_of(c)} for c in step.conditions]


def overlap(a: Conditions, b: Conditions) -> Overlap:
    unknown = False
    for fact in a.keys() & b.keys():
        both = intersect(a[fact], b[fact])
        if both is None:
            return "disjoint"
        if isinstance(both, Opaque):
            unknown = True
    return "unknown" if unknown else "overlap"


@dataclass(frozen=True)
class _Entry:
    number: int  # step number
    target: str
    value: Operand
    alts: list[Conditions]
    text: str


def _entries(rule: Rule) -> list[_Entry]:
    out: list[_Entry] = []
    for number, step in enumerate(rule.statements, 1):
        if step.kind != "if":
            continue
        for a in step.actions:
            if a.kind is ActionKind.SET and a.operand is not None:
                out.append(
                    _Entry(number, a.target, a.operand, alternatives(step), render_statement(step))
                )
    return out


def _verdict(a: _Entry, b: _Entry) -> Verdict | None:
    best: Overlap = "disjoint"
    for x in a.alts:
        for y in b.alts:
            o = overlap(x, y)
            if o == "overlap":
                best = "overlap"
            elif o == "unknown" and best == "disjoint":
                best = "unknown"
    if best == "disjoint":
        return None
    if best == "unknown" or a.value.unconfirmed or b.value.unconfirmed:
        return "unknown"
    return "same" if a.value.text.strip().lower() == b.value.text.strip().lower() else "conflict"


def check_conflicts(rule: Rule, ctx: ValidationContext) -> list[Issue]:
    rid = rule.metadata.id
    mine = _entries(rule)
    issues: list[Issue] = []

    for i, a in enumerate(mine):
        for b in mine[i + 1 :]:
            if a.target != b.target or a.alts != b.alts:
                continue
            if a.value.unconfirmed or b.value.unconfirmed:
                continue
            if a.value.text.strip().lower() != b.value.text.strip().lower():
                issues.append(
                    Issue(
                        "error",
                        "conflicts",
                        f"steps {a.number} and {b.number} have the same conditions but set "
                        f"'{a.target}' to '{a.value.text}' and '{b.value.text}'. Only one can win; "
                        f"step {b.number} can never take effect. Change one set of conditions or "
                        "merge the steps.",
                        "Rule",
                        rid,
                    )
                )

    rank = {"conflict": 3, "unknown": 2, "same": 1}
    for other_id in sorted(ctx.other_rules):
        if other_id == rid:
            continue
        theirs = _entries(ctx.other_rules[other_id])
        worst: dict[str, tuple[Verdict, _Entry, _Entry]] = {}
        for a in mine:
            for b in theirs:
                if a.target != b.target:
                    continue
                v = _verdict(a, b)
                if v is not None and (a.target not in worst or rank[v] > rank[worst[a.target][0]]):
                    worst[a.target] = (v, a, b)
        for target, (v, a, b) in sorted(worst.items()):
            where = (
                f"step {a.number} here ({a.text}) and step {b.number} in '{other_id}' ({b.text})"
            )
            if v == "conflict":
                issues.append(
                    Issue(
                        "error",
                        "conflicts",
                        f"this rule and '{other_id}' can both set '{target}' for the same case but "
                        f"to different values: {where}. Decide which rule should win and change "
                        "the conditions so they do not overlap.",
                        "Rule",
                        rid,
                    )
                )
            elif v == "same":
                issues.append(
                    Issue(
                        "warning",
                        "conflicts",
                        f"this rule and '{other_id}' both set '{target}' to '{a.value.text}' under "
                        f"overlapping conditions: {where}. One of them may be redundant.",
                        "Rule",
                        rid,
                    )
                )
            else:
                issues.append(
                    Issue(
                        "warning",
                        "conflicts",
                        f"this rule and '{other_id}' both set '{target}', and a value is not "
                        f"confirmed yet, so overlap cannot be ruled out: {where}. Confirm the "
                        "value, then run the check again.",
                        "Rule",
                        rid,
                    )
                )
    return issues
