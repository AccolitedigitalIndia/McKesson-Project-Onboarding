"""A mock of the rules engine, for one rule: ``required_documents``.

TODO(rules-engine): MOCK. The real engine reads the rule version the workflow pinned (markdown,
numbered rules, examples) and evaluates it against the onboarding's data. This one only knows the
documents the rule's own examples list for each customer type, and answers that one rule; every
other rule is still not satisfied (as ``NoRules``). It exists so the facts and the screen that
depend on ``required_documents`` have an answer. Replace it with the engine, and keep the
``RuleEvaluator`` shape: ``satisfied(rule_key, state)``.

The state is only read for the customer type. Nothing here logs a value (ADR-0005).
"""

from __future__ import annotations

from wf_engine.rules import NoRules
from wf_engine.state.models import OnboardingState

# The "Documents per archetype" of the rule's examples (W-9, bank statement, state license copy...).
# For every license state the rule also asks for the state license copy: the mock has no license
# state, so every customer is asked for it.
DOCUMENTS_BY_CUSTOMER_TYPE: dict[str, tuple[str, ...]] = {
    "independent_pharmacy": ("w_9", "bank_statement", "state_license_copy"),
    "gpo": ("w_9", "state_license_copy"),
    "ltc_facility": ("w_9", "bank_statement", "credit_application", "state_license_copy"),
    "healthcare_network": ("w_9", "bank_statement", "state_license_copy"),
    "other": ("w_9", "state_license_copy"),
}
# TODO(rules-engine): MOCK. The two rules S13 starts on. The real ones decide which
# declarations a customer needs and whether the information they need is validated; here both
# are simply "yes", so the step can run end to end.
MOCKED_RULES = frozenset(
    {"required_documents", "declarations_required", "declaration_form_requirements"}
)


class MockRules(NoRules):
    """Answers ``required_documents`` from a table; every other rule is not satisfied."""

    def satisfied(self, rule_key: str, state: OnboardingState) -> bool:
        if rule_key == "required_documents":
            return self.required_documents(state.attributes.get("customer_type")) != ()
        if rule_key in ("declarations_required", "declaration_form_requirements"):
            return True
        return super().satisfied(rule_key, state)

    def documents(self, rule_key: str, state: OnboardingState) -> tuple[str, ...]:
        if rule_key == "required_documents":
            return self.required_documents(state.attributes.get("customer_type"))
        return ()

    @staticmethod
    def required_documents(customer_type: object) -> tuple[str, ...]:
        """The documents the customer is asked for: none when the type is not known."""
        return DOCUMENTS_BY_CUSTOMER_TYPE.get(str(customer_type), ())
