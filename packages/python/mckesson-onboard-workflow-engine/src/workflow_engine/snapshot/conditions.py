"""Condition trees and fact expressions.

A condition is ``all``, ``any`` and ``not`` over facts:
``{"all": [{"fact": "a"}, {"not": {"fact": "b"}}]}``.
A fact expression is a condition that may also use the **primitives**, which appear only
inside a fact
(and in a step's ``done_when``):

==========================================  ==================================================
``{"event_seen": "key"}``                   an event of this type was recorded for the onboarding
``{"case_exists": true}``                   the onboarding record exists
``{"value_present": "field"}``              the field has a current value
``{"identifier_present": "hin"}``         the customer (tenant) has an identifier of this type
``{"value_equals": {"field", "value"}}``    the current value equals this
``{"value_includes": {"field", "value"}}``  a list-valued field contains this
``{"value_status": {"any_of": [...]}}``     a current value has one of these validation statuses
``{"document_present": "key"}``             a current document of this type exists
``{"document_signed": "key"}``              it exists and is signed
``{"document_status": {...}}``              the scan or validation status of a document
``{"customer_type_in": ["gpo", ...]}``     the customer type of the onboarding is one of these
``{"decision_is": {"kind", "outcomes"}}``   the current decision of this kind has one of these
``{"step_done": "S10"}``                    that step is done
``{"rule_satisfied": "key"}``               the rule engine says the rule has an answer
``{"task_complete": "queue"}``              ``done_when`` only; not implemented, always false
==========================================  ==================================================

This module only reads the trees: their shape, and which facts, steps and rules they name.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

COMBINATORS = ("all", "any", "not")
PRIMITIVES = (
    "event_seen",
    "case_exists",
    "value_present",
    "identifier_present",
    "value_equals",
    "value_includes",
    "value_status",
    "document_present",
    "document_signed",
    "document_status",
    "decision_is",
    "customer_type_in",
    "step_done",
    "rule_satisfied",
    "task_complete",
)


def _is_str(arg: Any) -> bool:
    return isinstance(arg, str) and arg != ""


def _strings(arg: Any) -> bool:
    return isinstance(arg, list) and bool(arg) and all(_is_str(x) for x in arg)


def _keys(arg: Any, required: set[str], optional: frozenset[str] = frozenset()) -> bool:
    return isinstance(arg, dict) and required <= set(arg) <= required | optional


_ARGS: dict[str, Callable[[Any], bool]] = {
    "event_seen": _is_str,
    "case_exists": lambda a: a is True,
    "value_present": _is_str,
    "identifier_present": _is_str,
    "value_equals": lambda a: _keys(a, {"field", "value"}) and _is_str(a["field"]),
    "value_includes": lambda a: _keys(a, {"field", "value"}) and _is_str(a["field"]),
    "value_status": lambda a: _keys(a, {"any_of"}, frozenset({"field"})) and _strings(a["any_of"]),
    "document_present": _is_str,
    "document_signed": _is_str,
    "document_status": lambda a: (
        isinstance(a, dict)
        and bool(set(a) & {"scan_any_of", "validation_any_of"})
        and set(a) <= {"document", "scan_any_of", "validation_any_of"}
        and all(_strings(v) for k, v in a.items() if k.endswith("any_of"))
    ),
    "decision_is": lambda a: (
        _keys(a, {"kind", "outcomes"}) and _is_str(a["kind"]) and _strings(a["outcomes"])
    ),
    "customer_type_in": _strings,
    "step_done": _is_str,
    "rule_satisfied": _is_str,
    "task_complete": _is_str,
}


def shape_problems(expr: Any, path: str = "") -> list[str]:
    """What is wrong with the shape of an expression, as messages (empty if nothing)."""
    if not isinstance(expr, dict) or len(expr) != 1:
        return [f"{path or 'expression'}: must be an object with exactly one key"]
    ((op, arg),) = expr.items()
    if op in ("all", "any"):
        if not isinstance(arg, list) or not arg:
            return [f"{path}.{op}: must be a non-empty list"]
        return [p for i, x in enumerate(arg) for p in shape_problems(x, f"{path}.{op}[{i}]")]
    if op == "not":
        return shape_problems(arg, f"{path}.not")
    if op == "fact":
        return [] if _is_str(arg) else [f"{path}.fact: must be a fact key"]
    if op not in _ARGS:
        return [f"{path}.{op}: not a known primitive"]
    return [] if _ARGS[op](arg) else [f"{path}.{op}: wrong argument"]


def walk(expr: Any) -> Iterator[tuple[str, Any]]:
    """Every (operator, argument) in the tree, combinators included."""
    if not isinstance(expr, dict):
        return
    for op, arg in expr.items():
        yield op, arg
        if op in ("all", "any"):
            for child in arg:
                yield from walk(child)
        elif op == "not":
            yield from walk(arg)


def fact_refs(expr: Any) -> set[str]:
    return {arg for op, arg in walk(expr) if op == "fact"}


def step_refs(expr: Any) -> set[str]:
    return {arg for op, arg in walk(expr) if op == "step_done"}


def negated_step_refs(expr: Any, negated: bool = False) -> set[str]:
    """The steps a ``step_done`` names while under an odd number of ``not``. Such a condition can
    make the set of done steps flip back and forth, so it is refused when a workflow is
    published."""
    found: set[str] = set()
    if not isinstance(expr, dict):
        return found
    for op, arg in expr.items():
        if op == "step_done" and negated and isinstance(arg, str):
            found.add(arg)
        elif op in ("all", "any") and isinstance(arg, list):
            for child in arg:
                found |= negated_step_refs(child, negated)
        elif op == "not":
            found |= negated_step_refs(arg, not negated)
    return found


def rule_refs(expr: Any) -> set[str]:
    return {arg for op, arg in walk(expr) if op == "rule_satisfied"}
