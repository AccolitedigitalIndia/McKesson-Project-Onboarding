"""parse_snapshot(raw): strict parsing.

Unknown fields are rejected, and so is a snapshot that does not hold together: duplicate fact keys
or step codes, an expression of a shape that is not known, a fact, step or rule that is named and
does not exist, a fact that depends on itself. The hash of the stored snapshot is checked where it
is stored (the database compares it); this module checks the structure.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from pydantic import ValidationError

from workflow_engine.snapshot.conditions import (
    fact_refs,
    negated_step_refs,
    rule_refs,
    shape_problems,
    step_refs,
)
from workflow_engine.snapshot.models import Snapshot


class SnapshotError(ValueError):
    """The snapshot cannot be used. ``problems`` lists why, one message each."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems[:5]) + (" ..." if len(problems) > 5 else ""))
        self.problems = problems


def _cycles(snapshot: Snapshot) -> list[str]:
    """A fact that, through the facts it uses, depends on itself can never be worked out."""
    uses = {f.fact_key: fact_refs(f.expression) for f in snapshot.facts}
    found: list[str] = []

    def visit(key: str, path: tuple[str, ...]) -> None:
        if key in path:
            found.append(" -> ".join((*path[path.index(key) :], key)))
            return
        for nxt in sorted(uses.get(key, ())):
            if nxt in uses:
                visit(nxt, (*path, key))

    for key in sorted(uses):
        visit(key, ())
    return sorted(set(found))


def validate(snapshot: Snapshot) -> list[str]:
    from workflow_engine.actions import params_problems  # here: actions imports this package

    problems: list[str] = []
    fact_keys = [f.fact_key for f in snapshot.facts]
    codes = [s.code for s in snapshot.steps]
    problems += [
        f"duplicate fact key {k}" for k in sorted({k for k in fact_keys if fact_keys.count(k) > 1})
    ]
    problems += [
        f"duplicate step code {c}" for c in sorted({c for c in codes if codes.count(c) > 1})
    ]
    rules = {r.rule for r in snapshot.rule_versions}
    expressions: list[tuple[str, dict[str, Any]]] = [
        (f"fact {f.fact_key}", f.expression) for f in snapshot.facts
    ]
    for step in snapshot.steps:
        expressions.append((f"{step.code} done_when", step.done_when))
        expressions += [
            (f"{step.code} dependency {d.label!r}", d.condition) for d in step.dependencies
        ]
    field_keys = {d.field_key for d in snapshot.data_fields}
    types = set(snapshot.document_types)
    for step in snapshot.steps:
        for need in step.documents:
            where = f"{step.code} documents"
            if (need.type is None) == (need.from_rule is None):
                problems.append(
                    f"{where}: each entry names a type or a rule, not both, not neither"
                )
            elif need.type is not None and need.type not in types:
                problems.append(f"{where}: no document type {need.type}")
            elif need.from_rule is not None and need.from_rule not in rules:
                problems.append(f"{where}: no rule {need.from_rule}")
    for step in snapshot.steps:
        for action in step.actions:
            where = f"{step.code} action {action.position}"
            problems += [f"{where}: {p}" for p in params_problems(action, field_keys)]
            only_if = action.params.get("only_if")
            if isinstance(only_if, dict):
                expressions.append((f"{where} only_if", only_if))
            when = action.params.get("when")
            if isinstance(when, dict):
                expressions.append((f"{where} when", when))
    for where, expr in expressions:
        shape = shape_problems(expr)
        problems += [f"{where}: {p}" for p in shape]
        if shape:
            continue
        problems += [f"{where}: no fact {k}" for k in sorted(fact_refs(expr) - set(fact_keys))]
        problems += [f"{where}: no step {c}" for c in sorted(step_refs(expr) - set(codes))]
        problems += [
            f"{where}: step_done {c} under not can flip the done steps back and forth"
            for c in sorted(negated_step_refs(expr))
        ]
        problems += [f"{where}: no rule {r}" for r in sorted(rule_refs(expr) - rules)]
    problems += [f"facts depend on themselves: {c}" for c in _cycles(snapshot)]
    return problems


def parse_snapshot(raw: Mapping[str, Any] | str | bytes) -> Snapshot:
    """The snapshot, or a ``SnapshotError`` that says why not."""
    try:
        data = json.loads(raw) if isinstance(raw, str | bytes) else raw
        snapshot = Snapshot.model_validate(data)
    except (ValidationError, ValueError) as exc:
        if isinstance(exc, ValidationError):
            where = sorted({".".join(str(p) for p in e["loc"]) or "snapshot" for e in exc.errors()})
            raise SnapshotError([f"{w}: not valid" for w in where]) from None
        raise SnapshotError(["not JSON"]) from None
    problems = validate(snapshot)
    if problems:
        raise SnapshotError(problems)
    return snapshot
