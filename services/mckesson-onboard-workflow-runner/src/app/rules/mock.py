"""A mock of the rules engine: ``required_documents`` and a few rules that depend on it.

TODO(rules-engine): MOCK. The real engine reads the rule version the workflow pinned (markdown,
numbered rules, examples) and evaluates it against the onboarding's data. This one only knows the
documents the rule's own examples list for each customer type, and a few simple answers
(``MOCKED_RULES`` lists them); every other rule is still not satisfied (as ``NoRules``). It exists
so the facts and the screen that depend on these rules have an answer. Replace it with the engine,
and keep the ``RuleEvaluator`` shape: ``satisfied(rule_key, state)``.

The state is read for the customer type and the documents. Nothing here logs a value (ADR-0005).
"""

from __future__ import annotations

from workflow_engine import documents
from workflow_engine.rules import NoRules
from workflow_engine.state.models import OnboardingState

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
# TODO(rules-engine): MOCK. Rules answered "yes" for every onboarding, so the steps that start on
# them can run end to end. The real ones decide, from the onboarding's data, whether each is true:
#   declarations_required, declaration_form_requirements  S13: which declarations apply, and the
#                                                         information they need is validated
#   gpo_enrollment_needed        S12: the GPO requires enrollment (always yes, as decided)
#   gpo_form_requirements        S12: the information the GPO form needs is validated
#   credit_requirements          S10: the information and documents credit requires are in
#   sap_account_requirements     S15: every value the account needs in SAP is validated
#   customer_center_requirements S17: the information Customer Center setup needs is validated
#   tech_setup_requirements      S18: the information technology setup needs is validated
ALWAYS_YES = frozenset(
    {
        "declarations_required",
        "declaration_form_requirements",
        "gpo_enrollment_needed",
        "gpo_form_requirements",
        "credit_requirements",
        "sap_account_requirements",
        "customer_center_requirements",
        "tech_setup_requirements",
    }
)
# TODO(rules-engine): MOCK. ``intake_requirements`` (step S06 finishes on it). The real rule is
# "every required answer, document and signed form is in". This one checks the documents only:
# every document ``required_documents`` lists for the customer type is uploaded, scanned clean and
# checked (passed, or resolved by a person). The required answers and the signed forms are not
# checked (a signed form cannot be recorded yet, see E09), and an unknown customer type is never
# satisfied, as for ``required_documents``.
MOCKED_RULES = ALWAYS_YES | {"required_documents", "intake_requirements"}


class MockRules(NoRules):
    """Answers the rules of ``MOCKED_RULES``; every other rule is not satisfied."""

    def satisfied(self, rule_key: str, state: OnboardingState) -> bool:
        if rule_key == "required_documents":
            return self.required_documents(state.attributes.get("customer_type")) != ()
        if rule_key == "intake_requirements":
            needed = self.required_documents(state.attributes.get("customer_type"))
            return bool(needed) and all(
                documents.stage(state.documents.get(key)) == documents.VERIFIED for key in needed
            )
        if rule_key in ALWAYS_YES:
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
