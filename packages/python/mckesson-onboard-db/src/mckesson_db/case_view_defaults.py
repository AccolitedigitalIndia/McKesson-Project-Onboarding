# ruff: noqa: E501
"""The default department case views, as data (the workflow release seeds them).

One template per department. A template shows the header fields every viewer gets and a few data
fields; only fields that are public/internal and not personal data are listed (the seed function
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


def seed_sql() -> list[str]:
    """Idempotent SQL: the default templates, their fields and role mappings."""
    out: list[str] = []
    for code, name in DEPARTMENT_NAMES.items():
        header = "[" + ", ".join(f'"{h}"' for h in HEADER_FIELDS) + "]"
        out.append(
            "INSERT INTO config.case_view_template (created_by, updated_by, code, version_no, "
            "status, name, department, header_fields, published_at, published_by) "
            f"SELECT '{SYSTEM_UID}', '{SYSTEM_UID}', '{code}', 1, 'published', "
            f"'{name} case view', '{code}', '{header}'::jsonb, now(), '{SYSTEM_UID}' "
            f"WHERE NOT EXISTS (SELECT 1 FROM config.case_view_template WHERE code = '{code}')"
        )
        for role in (f"{code}.team_lead", f"{code}.specialist"):
            out.append(
                "INSERT INTO config.case_view_role (created_by, updated_by, role, template_code) "
                f"VALUES ('{SYSTEM_UID}', '{SYSTEM_UID}', '{role}', '{code}') "
                "ON CONFLICT (role) DO NOTHING"
            )
        for position, key in enumerate(FIELDS.get(code, []), start=1):
            out.append(
                "INSERT INTO config.case_view_field (created_by, updated_by, template_uid, "
                f"data_field_uid, position) SELECT '{SYSTEM_UID}', '{SYSTEM_UID}', t.uid, f.uid, "
                f"{position} FROM config.case_view_template t, config.data_field f "
                f"WHERE t.code = '{code}' AND t.version_no = 1 AND f.field_key = '{key}' "
                "AND f.sensitivity IN ('public', 'internal') AND NOT f.is_pii "
                "ON CONFLICT (template_uid, data_field_uid) DO NOTHING"
            )
    return out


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


def task_type_sql() -> list[str]:
    """Idempotent SQL: the default task types, then the type of every open department task."""
    out = [
        "INSERT INTO config.task_type (created_by, updated_by, code, name, department, match_title, "
        "assign_within_minutes, repeat_every_minutes) "
        f"VALUES ('{SYSTEM_UID}', '{SYSTEM_UID}', '{code}', '{name}', '{department}', '{pattern}', "
        f"{minutes}, {REPEAT_MINUTES}) ON CONFLICT (code) DO NOTHING"
        for code, name, department, pattern, minutes in TASK_TYPES
    ]
    out.append(
        "UPDATE runtime.task t SET task_type = (SELECT k.code FROM config.task_type k "
        "WHERE k.enabled AND k.department = split_part(t.for_role, '.', 1) "
        "AND t.title LIKE k.match_title ORDER BY length(k.match_title) DESC, k.code LIMIT 1) "
        "WHERE t.task_type IS NULL AND t.for_user_type = 'internal' "
        "AND t.status IN ('open', 'in_progress') "
        "AND split_part(t.for_role, '.', 1) IN ('credit', 'mdm', 'gpo', 'technology', 'customer_success')"
    )
    return out
