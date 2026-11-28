"""RuleEvaluator: how the controller asks the rule engine.

``satisfied(rule_key, state)`` says whether the rule has an answer for this onboarding's data. The
real rule engine reads the pinned rule version (markdown with a numbered rule and examples) and the
current values. It is not written: ``NoRules`` answers "not satisfied" for every rule, which is what
every rule fact is at the start of an onboarding, because the customer data it needs does not exist
yet. A fact that names a rule stays false until a real evaluator is passed in.
"""

from __future__ import annotations

from typing import Protocol

from wf_engine.state.models import OnboardingState


class RuleEvaluator(Protocol):
    def satisfied(self, rule_key: str, state: OnboardingState) -> bool: ...


class NoRules:
    """The stand-in for the rule engine: no rule is satisfied."""

    def satisfied(self, rule_key: str, state: OnboardingState) -> bool:
        return False
