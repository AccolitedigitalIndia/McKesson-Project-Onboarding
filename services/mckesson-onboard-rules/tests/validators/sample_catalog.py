"""A fact catalog for the 11 sample rules (`Sample_Rules_Onboarding`): name -> label.

Labels are what the example tables use as column headings. Facts and outcomes follow the
catalog table at the end of that document, plus the few working names the sample rules add
(`missing_documents`, `parent_account_number`, `auto_apply_enabled`, ...).
"""

from __future__ import annotations

from pathlib import Path

from onboard_rules.validators import StaticCatalog

# packages/python/mckesson-onboard-rule-schema/tests/samples (the WI-5 sample rules; not copied)
SAMPLES_DIR = (
    Path(__file__).resolve().parents[4]
    / "packages"
    / "python"
    / "mckesson-onboard-rule-schema"
    / "tests"
    / "samples"
)
SEEDS_DIR = Path(__file__).resolve().parent / "seeds"

FACTS = {
    "est_drug_spend": "Estimated spend",
    "location_count": "Locations",
    "site_count": "Sites",
    "existing_customer": "existing_customer",
    "existing_parent_account": "Existing parent",
    "sap_account_type": "Account type",
    "specialty": "Specialty",
    "account_hierarchy": "Hierarchy",
    "customer_group_count": "Customer groups",
    "hierarchy_depth": "Hierarchy depth",
    "designations": "Designations",
    "distribution_type": "Distribution",
    "gpo_type": "GPO type",
    "documents_received": "Received",
    "extraction_confidence": "Confidence",
    "validation_result": "API validation",
    "document_type": "Document type",
    "underwriting_status": "Underwriting status",
    "open_case_count": "Open cases",
    "parent_account_number": "Parent has number",
    "step": "Step",
    "start_date": "Start",
    "days_in_queue": "Days in queue",
    "auto_apply_enabled": "Auto-apply enabled",
    "annual_spend": "Annual spend",
    "health_system": "Health system",
}

OUTCOMES = {
    "account_request_type": "Request type",
    "bulk_upload": "Bulk upload",
    "intake_path": "Path",
    "assumption_flag": "Flag",
    "can_create": "Result",
    "form_set": "Result",
    "package_complete": "Package complete",
    "missing_documents": "Missing documents",
    "enhanced_docs_required": "Result",
    "shell_account_eligible": "Result",
    "mdm_queue": "Result",
    "due_date": "Due",
    "escalation_threshold": "Escalation",
    "review_route": "Day-one result",
    "priority": "Priority",
    "path": "Path",
}

# account_request_type is both an outcome (rule 1) and a fact (rule 7).
CATALOG = StaticCatalog({**FACTS, "account_request_type": "Request type"}, OUTCOMES)


def sample_text(name: str) -> str:
    (path,) = [p for p in SAMPLES_DIR.glob("*.md") if p.stem.endswith(name)]
    return path.read_text(encoding="utf-8")
