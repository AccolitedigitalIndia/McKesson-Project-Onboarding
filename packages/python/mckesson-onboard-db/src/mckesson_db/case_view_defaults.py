# ruff: noqa: E501
"""The default department case views and task types, as data (TASK_0004 seeds them).

One template per department. A template shows the header fields every viewer gets and a few data
fields; only fields that are public/internal and not personal data are listed (the migration
skips any other). The roles of a department (team lead and specialist) share its template.
"""

from __future__ import annotations

SYSTEM_UID = "ffffffff-ffff-ffff-ffff-ffffffffffff"
DEPARTMENT_NAMES = {
    "onboarding": "Onboarding",
    "credit": "Credit",
    "mdm": "MDM",
    "gpo": "GPO",
    "technology": "Technology",
    "customer_success": "Customer Success",
}
HEADER_FIELDS = ["customer_name", "case_id", "status", "opportunity", "own_progress"]
FIELDS = {
    "credit": ["location_count", "services"],
    "mdm": [
        "sap_account_number",
        "sap_account_type",
        "ship_to_confirmed",
        "hin_lookup",
        "hin_issued",
        "location_count",
    ],
    "gpo": ["gpo_status", "location_count", "services"],
    "technology": ["services", "site_count"],
    "customer_success": ["services", "location_count"],
}


# The default task types (``config.task_type``), from the 7 steps of workflow v2.1; the SLAs were
# agreed on 2026-12-18. (code, name, department, match_title, assign within in business minutes)
TASK_TYPES = [
    (
        "mdm_shell_account",
        "Create the shell account in SAP",
        "mdm",
        "Create the shell account%",
        240,
    ),
    ("credit_review", "Credit review", "credit", "Credit review%", 240),
    (
        "mdm_account_review",
        "Review and create the SAP account",
        "mdm",
        "Review and create the SAP account%",
        240,
    ),
    ("gpo_enrollment", "GPO enrollment", "gpo", "GPO enrollment%", 240),
    (
        "gpo_manufacturer_declaration",
        "Manufacturer Declaration",
        "gpo",
        "Manufacturer Declaration%",
        480,
    ),
    ("technology_setup", "Technology setup", "technology", "Technology setup%", 960),
    (
        "customer_success_activation",
        "Customer Center activation and training",
        "customer_success",
        "Activate Customer Center%",
        960,
    ),
    (
        "mdm_lift_order_block",
        "Check the record and lift the order block",
        "mdm",
        "Check the account record%",
        120,
    ),
    ("mdm_lift_refused", "Lift refused: fix and confirm again", "mdm", "Lift refused%", 120),
    ("mdm_master_data_rejection", "Master data rejection", "mdm", "Master data rejection%", 120),
    ("credit_document_review", "Credit document review", "credit", "Review%", 480),
    ("mdm_document_review", "MDM document review", "mdm", "Review%", 480),
    ("gpo_document_review", "GPO document review", "gpo", "Review%", 480),
    ("technology_document_review", "Technology document review", "technology", "Review%", 480),
]
REPEAT_MINUTES = 480  # the alert repeats every business day
