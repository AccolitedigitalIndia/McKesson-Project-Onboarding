"""What a condition that is false is waiting for.

``unmet(expr, ctx)`` walks a condition that is false and lists the facts that are not true and the
**needs** behind them: the primitives that would have to become true. A need says what kind of
thing is missing and which one:

``event``       an event of this type has not been seen (``key`` is the event type)
``decision``    no decision of this kind has one of these outcomes (``key`` the kind)
``value``       the field has no value, or not this value (``key`` the field)
``identifier``  the customer has no identifier of this type (``key`` the type)
``document``    the document is missing, or not signed
``step``        another step is not done (``key`` the step code)
``rule``        a rule is not satisfied (``key`` the rule)
``task``        a person has not completed their task in this queue
``status``      a value or document has not reached a status

Only what could still become true is listed: a branch that is already true is left out, and so is
what sits under a ``not``, because something happening cannot make that true. Which *events* can
supply a need is not known here: that is configuration (what each event records), and the worker
matches the two.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from workflow_engine.condition_eval import EvalContext


@dataclass(frozen=True)
class Need:
    kind: str
    key: str
    outcomes: tuple[str, ...] = ()
    detail: str = ""


@dataclass
class Unmet:
    facts: list[str] = field(default_factory=list)
    needs: list[Need] = field(default_factory=list)

    def add(self, other: Unmet) -> None:
        for f in other.facts:
            if f not in self.facts:
                self.facts.append(f)
        for n in other.needs:
            if n not in self.needs:
                self.needs.append(n)


def _primitive_need(op: str, arg: Any) -> Need | None:
    match op:
        case "event_seen":
            return Need("event", arg)
        case "value_present":
            return Need("value", arg)
        case "identifier_present":
            return Need("identifier", arg)
        case "value_equals" | "value_includes":
            return Need("value", arg["field"], (str(arg["value"]),))
        case "value_status":
            return Need("status", "value", tuple(arg["any_of"]))
        case "document_present":
            return Need("document", arg)
        case "document_signed":
            return Need("document", arg, ("signed",))
        case "document_status":
            return Need("status", arg.get("document", "document"))
        case "decision_is":
            return Need("decision", arg["kind"], tuple(arg["outcomes"]))
        case "customer_type_in":
            return Need("attribute", "customer_type", tuple(arg))
        case "step_done":
            return Need("step", arg)
        case "rule_satisfied":
            return Need("rule", arg)
        case "task_complete":
            return Need("task", arg)
    return None  # case_exists, and a combinator


def unmet(expr: dict[str, Any], ctx: EvalContext) -> Unmet:
    """The facts and needs that keep this condition false. Empty if it is true."""
    out = Unmet()
    if ctx.check(expr):
        return out
    ((op, arg),) = expr.items()
    if op == "all":
        for child in arg:
            if not ctx.check(child):
                out.add(unmet(child, ctx))
    elif op == "any":
        for child in arg:  # none is true, or the condition would be
            out.add(unmet(child, ctx))
    elif op == "not":
        pass  # it is true while its operand is false: no event can help
    elif op == "fact":
        out.facts.append(arg)
        out.add(unmet(ctx.snapshot.fact(arg).expression, ctx))
    else:
        need = _primitive_need(op, arg)
        if need is not None:
            out.needs.append(need)
    return out
