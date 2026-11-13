"""Facts and outcomes the 11 sample onboarding rules use, for the catalog tests."""

from __future__ import annotations

# `uses:` / `produces:` of the 11 sample onboarding rules (Sample_Rules_Onboarding.html).
# Every name here must exist in the catalog: it is what the rule editor's
# "missing facts" validation checks against.
SAMPLE_RULES: dict[str, tuple[set[str], set[str]]] = {
    "intake.account_structure": (
        {"location_count", "existing_parent_account", "existing_customer"},
        {"account_request_type", "bulk_upload"},
    ),
    "intake.existing_customer": ({"existing_customer"}, {"intake_path", "assumption_flag"}),
    "account.sequencing": ({"account_hierarchy", "parent_account_number"}, {"can_create"}),
    "packet.form_set": (
        {"sap_account_type", "specialty", "account_hierarchy", "gpo_type", "designations"},
        {"form_set"},
    ),
    "credit.submission_complete": (
        {"documents_received", "enhanced_docs_required"},
        {"package_complete", "missing_documents"},
    ),
    "credit.enhanced_docs_required": ({"est_drug_spend"}, {"enhanced_docs_required"}),
    "shell_account.eligible": (
        {"account_hierarchy", "account_request_type", "open_case_count", "underwriting_status"},
        {"shell_account_eligible"},
    ),
    "mdm.routing": (
        {"est_drug_spend", "site_count", "customer_group_count", "hierarchy_depth"},
        {"mdm_queue"},
    ),
    "sla.due_date": (
        {"step", "start_date", "sap_account_type", "distribution_type"},
        {"due_date", "escalation_threshold"},
    ),
    "document.confidence_routing": (
        {"document_type", "extraction_confidence", "validation_result"},
        {"review_route"},
    ),
    "queue.priority": ({"est_drug_spend", "days_in_queue", "distribution_type"}, {"priority"}),
}

CATEGORIES = {
    "account",
    "customer",
    "credit",
    "packet",
    "routing",
    "sla",
    "document",
    "case",
    "licensing",
}
