"""RuleEvaluator: how the controller asks the rule engine.

``satisfied(rule_key, state)`` says whether the rule has an answer for this onboarding's data. The
real rule engine reads the pinned rule version (markdown with a numbered rule and examples) and the
current values. It is not written: ``NoRules`` answers "not satisfied" for every rule, which is what
every rule fact is at the start of an onboarding, because the customer data it needs does not exist
yet. A fact that names a rule stays false until a real evaluator is passed in.
"""

from __future__ import annotations

from typing import Protocol

from workflow_engine.state.models import OnboardingState


class RuleEvaluator(Protocol):
    def satisfied(self, rule_key: str, state: OnboardingState) -> bool: ...

    def documents(self, rule_key: str, state: OnboardingState) -> tuple[str, ...]:
        """The document types a rule asks for (``required_documents``). Empty: none."""
        ...


class NoRules:
    """The stand-in for the rule engine: no rule is satisfied.

    TODO(rules-engine): INTEGRATE THE RULES ENGINE. This is a stub: it reads no rule and calls
    nothing, it just answers False. About 52 facts (32 distinct rules, for example
    credit_requirements, intake_requirements, queue_priority, sla_due_date) are always false
    because of it, so every step that waits on one of them never starts. To integrate: write a
    ``RuleEvaluator`` that loads the rule version pinned in the snapshot (markdown, numbered rules,
    examples), evaluates it against ``state`` (the onboarding's values, identifiers, decisions and
    documents), and returns the real answer. Then pass it in place of ``NoRules`` where the
    controller is called (``app/runtime/evaluation.py``) and where the Workflow Runner derives the
    steps (``app/console/service.py``). Also decide whether to record which rules were asked and
    what they answered in ``runtime.evaluation_log`` (it keeps only the final facts today).
    """

    def satisfied(self, rule_key: str, state: OnboardingState) -> bool:
        # TODO(rules-engine): replace this stub with a call to the rules engine.
        return False

    def documents(self, rule_key: str, state: OnboardingState) -> tuple[str, ...]:
        # TODO(rules-engine): the documents a rule asks for. The stub asks for none.
        return ()
