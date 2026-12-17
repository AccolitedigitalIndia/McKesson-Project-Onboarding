"""evaluate_condition: and, or and not over facts and primitives.

``EvalContext`` holds what a condition is evaluated against: the snapshot (for the facts a condition
names), the state, the steps that are done (for ``step_done``) and the rule evaluator. A fact is
worked out once and remembered, and a fact that depends on itself raises ``FactCycle``: the parser
refuses such a snapshot, so this is a guard, not a case to handle.

``task_complete`` (a ``done_when`` primitive) would be a person completing a task in a queue.
Nothing in the state records that, so it is always false, and no seeded step uses it (S10 and
S15 are done when their start inputs are in: they queue their task when they start).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from workflow_engine.rules import RuleEvaluator
from workflow_engine.snapshot.models import Snapshot
from workflow_engine.state.models import OnboardingState


class FactCycle(RuntimeError):
    pass


@dataclass
class EvalContext:
    snapshot: Snapshot
    state: OnboardingState
    rules: RuleEvaluator
    steps_done: frozenset[str] = frozenset()
    _facts: dict[str, bool] = field(default_factory=dict)
    _active: list[str] = field(default_factory=list)

    def fact(self, key: str) -> bool:
        if key in self._facts:
            return self._facts[key]
        if key in self._active:
            raise FactCycle(" -> ".join((*self._active, key)))
        self._active.append(key)
        try:
            result = self.check(self.snapshot.fact(key).expression)
        finally:
            self._active.pop()
        self._facts[key] = result
        return result

    def check(self, expr: dict[str, Any]) -> bool:
        return evaluate_condition(expr, self)


def _decision_is(arg: dict[str, Any], state: OnboardingState) -> bool:
    return state.decisions.get(arg["kind"]) in arg["outcomes"]


def _document_status(arg: dict[str, Any], state: OnboardingState) -> bool:
    keys = [arg["document"]] if "document" in arg else list(state.documents)
    scan, validation = arg.get("scan_any_of"), arg.get("validation_any_of")
    for key in keys:
        doc = state.documents.get(key)
        if doc is None:
            continue
        if (scan is None or doc.scan_status in scan) and (
            validation is None or doc.validation_status in validation
        ):
            return True
    return False


def evaluate_condition(expr: dict[str, Any], ctx: EvalContext) -> bool:
    """True or false for a condition or fact expression, against the context."""
    ((op, arg),) = expr.items()
    state = ctx.state
    match op:
        case "all":
            return all(evaluate_condition(x, ctx) for x in arg)
        case "any":
            return any(evaluate_condition(x, ctx) for x in arg)
        case "not":
            return not evaluate_condition(arg, ctx)
        case "fact":
            return ctx.fact(arg)
        case "event_seen":
            return arg in state.events_seen
        case "case_exists":
            return state.exists
        case "value_present":
            return state.values.get(arg) is not None
        case "identifier_present":
            return bool(state.identifiers.get(arg))
        case "value_equals":
            return arg["field"] in state.values and state.values[arg["field"]] == arg["value"]
        case "value_includes":
            current = state.values.get(arg["field"])
            return isinstance(current, list) and arg["value"] in current
        case "value_status":
            return any(s in arg["any_of"] for s in state.value_statuses.values())
        case "document_present":
            return arg in state.documents
        case "document_signed":
            return arg in state.documents and state.documents[arg].signed
        case "document_status":
            return _document_status(arg, state)
        case "decision_is":
            return _decision_is(arg, state)
        case "customer_type_in":
            return state.attributes.get("customer_type") in arg
        case "step_done":
            return arg in ctx.steps_done
        case "rule_satisfied":
            return ctx.rules.satisfied(arg, state)
        case "task_complete":
            return False
    raise ValueError(f"unknown operator {op}")  # the parser refuses these first
