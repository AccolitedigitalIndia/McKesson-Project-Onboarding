"""The evaluator interface: the one place the rule engine plugs in.

Everything outside `app.engine` talks to `Evaluator`, never to a concrete engine, so
the engine chosen in MPL-233 (custom evaluator, json-logic, GoRules ZEN, DMN) only
needs a new adapter. The input is the engine-neutral `rule_schema.Rule` produced by
the shared parser; the output is a plain `EvaluationResult` that the service logs.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from rule_schema import Rule


class EvaluationError(Exception):
    """The rule cannot be evaluated (unconfirmed value, unsupported construct, bad value).

    The message is plain language and safe to return to the caller and to log.
    """


@dataclass(frozen=True)
class EvaluationResult:
    outputs: dict[str, Any]
    # Numbered steps (1-based, as written in the rule) that applied: the "matched row".
    matched_steps: list[int] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    # The facts after `assume` steps were applied (the inputs the decision was made on).
    effective_facts: dict[str, Any] = field(default_factory=dict)

    @property
    def decided(self) -> bool:
        return bool(self.outputs) or bool(self.flags)


class Evaluator(Protocol):
    #: Short engine name, stored with every logged decision.
    name: str

    def evaluate(self, rule: Rule, facts: dict[str, Any]) -> EvaluationResult:
        """Evaluate `rule` against `facts`. Pure and deterministic. Raises EvaluationError."""
        ...
