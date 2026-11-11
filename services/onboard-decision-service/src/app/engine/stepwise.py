"""Interim evaluator: reads the numbered steps of a `rule_schema.Rule` directly.

THIS IS A PLACEHOLDER FOR THE ENGINE DECISION IN MPL-233. It is a thin, dependency-free
interpreter of the shared step grammar (GRAMMAR.md) so the service works end to end now.
If MPL-233 picks another engine, it adds an adapter that implements `Evaluator`; nothing
else in the service changes.

Semantics (from GRAMMAR.md, "How the steps are meant to be read"):
- `assume` steps are applied first, on the facts as received, and the result is what the
  other steps see (`effective_facts`).
- `match: first` (default): for each outcome the first applying step sets it; an
  `Otherwise` step only fills outcomes nothing else set. `match: all`: `add` actions
  collect from every applying step.
- A step may read an outcome set by an earlier step.
- A missing fact makes a condition false, except `is not stated` / `is empty`.

Refused rather than guessed: steps or values still in `[ ]` (unconfirmed by the business),
`set ... plus/minus ...` and `raise ... one level` (not supported by this interim engine),
and ordering comparisons on values that are not numbers.
"""

from __future__ import annotations

from typing import Any

from rule_schema import ActionKind, Condition, Operator, Rule, Statement

from app.engine import values
from app.engine.base import EvaluationError, EvaluationResult

_ORDERING = {
    Operator.ABOVE: "above",
    Operator.AT_LEAST: "at_least",
    Operator.BELOW: "below",
    Operator.AT_MOST: "at_most",
}


class StepEvaluator:
    name = "steps-v0"

    def evaluate(self, rule: Rule, facts: dict[str, Any]) -> EvaluationResult:
        self._refuse_unsupported(rule)
        self._refuse_unconfirmed(rule)
        steps = list(enumerate(rule.statements, start=1))
        effective = dict(facts)
        outputs: dict[str, Any] = {}
        matched: list[int] = []
        flags: list[str] = []

        # 1. `assume` steps first, judged on the facts as received.
        for n, step in steps:
            if not any(a.kind is ActionKind.ASSUME for a in step.actions):
                continue
            if step.kind == "if" and not self._applies(step, facts):
                continue
            for a in step.actions:
                if a.kind is ActionKind.ASSUME and a.operand is not None:
                    effective[a.target] = values.output_value(a.operand.text)
                elif a.kind is ActionKind.FLAG:
                    self._flag(flags, a.target)
                else:
                    raise EvaluationError(f"step {n}: an 'assume' step may only assume and flag")
            matched.append(n)

        # 2. Everything else, in order.
        for n, step in steps:
            if any(a.kind is ActionKind.ASSUME for a in step.actions):
                continue
            if step.kind == "if" and not self._applies(step, {**effective, **outputs}):
                continue
            if self._act(n, step, outputs, flags):
                matched.append(n)

        return EvaluationResult(
            outputs=outputs, matched_steps=sorted(matched), flags=flags, effective_facts=effective
        )

    # ---- actions ----

    def _act(self, n: int, step: Statement, outputs: dict[str, Any], flags: list[str]) -> bool:
        took_effect = False
        for a in step.actions:
            if a.kind is ActionKind.SET and a.operand is not None:
                if a.target not in outputs:  # first applying step wins; Otherwise only fills gaps
                    outputs[a.target] = values.output_value(a.operand.text)
                    took_effect = True
            elif a.kind is ActionKind.ADD and a.operand is not None:
                existing = outputs.setdefault(a.target, [])
                if not isinstance(existing, list):
                    raise EvaluationError(f"step {n}: {a.target} is not a list, cannot add to it")
                existing.append(values.output_value(a.operand.text))
                took_effect = True
            elif a.kind is ActionKind.FLAG:
                took_effect = self._flag(flags, a.target) or took_effect
            else:
                raise EvaluationError(
                    f"step {n}: '{a.kind.value}' actions are not supported by the current "
                    "evaluator yet"
                )
        return took_effect

    @staticmethod
    def _flag(flags: list[str], name: str) -> bool:
        if name in flags:
            return False
        flags.append(name)
        return True

    # ---- conditions ----

    def _applies(self, step: Statement, scope: dict[str, Any]) -> bool:
        results = (self._holds(c, scope) for c in step.conditions)
        return all(results) if step.join == "and" else any(results)

    @staticmethod
    def _holds(cond: Condition, scope: dict[str, Any]) -> bool:
        fact = scope.get(cond.fact)
        op = cond.operator
        if op is Operator.NOT_STATED:
            return fact is None
        if op is Operator.EMPTY:
            return fact is None or fact == "" or fact == []
        if op is Operator.NOT_EMPTY:
            return not (fact is None or fact == "" or fact == [])
        if fact is None:
            return False  # a missing fact satisfies no comparison
        texts = [o.text for o in cond.operands]
        if op is Operator.IS:
            return values.equals(fact, texts[0])
        if op is Operator.IS_NOT:
            return not values.equals(fact, texts[0])
        if op is Operator.ONE_OF:
            return any(values.equals(fact, t) for t in texts)
        if op is Operator.INCLUDES:
            items = fact if isinstance(fact, list | tuple | set) else [fact]
            return any(values.equals(i, texts[0]) for i in items)
        return values.compare(fact, texts[0], _ORDERING[op])

    # ---- safety ----

    @staticmethod
    def _refuse_unsupported(rule: Rule) -> None:
        """Grammar v2 constructs this interim engine does not run: refuse before any step runs,
        so the answer does not depend on which facts happen to be supplied."""
        if rule.metadata.kind == "list":
            raise EvaluationError(
                f"'{rule.metadata.id}' is a list (a table of values other rules look up), "
                "not something that can be evaluated"
            )
        for n, step in enumerate(rule.statements, start=1):
            for c in step.conditions:
                if c.operator is Operator.WITHIN:
                    raise EvaluationError(
                        f"step {n}: date-window conditions ('is within ...') are not supported "
                        "by the current evaluator yet"
                    )
            for a in step.actions:
                if a.kind in (ActionKind.CALC, ActionKind.RAISE, ActionKind.LOOKUP):
                    raise EvaluationError(
                        f"step {n}: '{a.kind.value}' actions are not supported by the current "
                        "evaluator yet"
                    )

    @staticmethod
    def _refuse_unconfirmed(rule: Rule) -> None:
        for n, step in enumerate(rule.statements, start=1):
            if step.kind == "unconfirmed":
                raise EvaluationError(
                    f"step {n} is still open (the business has not confirmed it), "
                    "so this rule cannot decide yet"
                )
            operands = [o for c in step.conditions for o in c.operands]
            operands += [a.operand for a in step.actions if a.operand is not None]
            for o in operands:
                if o.unconfirmed:
                    raise EvaluationError(
                        f"step {n} uses a value that is not confirmed yet ([{o.text}]), "
                        "so this rule cannot decide yet"
                    )
