# ruff: noqa: E501
"""Database migration (Alembic), not a test: the default department case views and task types.

Seeds the default task types (``config.task_type``, the SLAs agreed on 2026-12-18) and gives the open
department tasks their type. Seeds one published case view per department (``config.case_view_template`` / ``case_view_field`` /
``case_view_role``). The views name data fields, and the workflow release creates those, so this runs
only where ``APPLY_WORKFLOW_RELEASES`` is true (the migrate Job sets it), like the releases, and logs
``case_views_seed_skipped`` otherwise. To seed later: ``alembic stamp TASK_0003`` and upgrade again with
the flag (``infra/devops/jobs/workflow-release-retry.yaml`` does it with ``--retry_from``). A field
that does not exist yet, is personal data, or is classified confidential or restricted is left out,
and a department that already has a template is left alone. The data is a frozen copy of
the defaults module of the models package (a test compares them). The downgrade removes nothing.

Revision ID: TASK_0004
Revises: TASK_0003
"""

import logging
import os

import sqlalchemy as sa
from alembic import op

revision = "TASK_0004"
down_revision = "TASK_0003"
branch_labels = None
depends_on = None

log = logging.getLogger("alembic.runtime.migration")

_SYS = "ffffffff-ffff-ffff-ffff-ffffffffffff"
_MCKESSON_TENANT = "00000000-0000-0000-0000-000000010000"
_PS_TENANT = "00000000-0000-0000-0000-000000020000"
_NAMES = {
    "onboarding": "Onboarding",
    "credit": "Credit",
    "mdm": "MDM",
    "gpo": "GPO",
    "technology": "Technology",
    "customer_success": "Customer Success",
}
_HEADER = '["customer_name", "case_id", "status", "opportunity", "own_progress"]'
_TYPES = [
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
_REPEAT_MINUTES = 480
_FIELDS = {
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


def _applies() -> bool:
    # the same values as the WFR_* releases accept
    return (os.environ.get("APPLY_WORKFLOW_RELEASES") or "").strip().lower() in ("1", "true", "yes")


def _restore_system_user(bind: sa.engine.Connection) -> None:
    """The rows below name the system user ("Workflow engine") as their author, and the audit
    foreign keys need it. A database that lost it (dev did) would fail on the first insert, and
    WFR_0004 restores it only when it releases, so it is put back here exactly as WFR_0004 does."""
    if bind.execute(sa.text('SELECT 1 FROM onboard."user" WHERE uid = :u'), {"u": _SYS}).first():
        return
    bind.execute(
        sa.text(
            'INSERT INTO onboard."user" (uid, user_type, email, display_name, status) '
            "VALUES (:u, 'internal', 'workflow-engine@system.invalid', 'Workflow engine', 'disabled') "
            "ON CONFLICT (uid) DO NOTHING"
        ),
        {"u": _SYS},
    )
    bind.execute(
        sa.text(
            "INSERT INTO onboard.user_tenant (user_uid, tenant_uid) SELECT :u, t.uid FROM onboard.tenant t "
            "WHERE t.uid IN (:mck, :ps) ON CONFLICT (user_uid, tenant_uid) DO NOTHING"
        ),
        {"u": _SYS, "mck": _MCKESSON_TENANT, "ps": _PS_TENANT},
    )
    log.warning("system_user_restored migration=TASK_0004 user=%s", _SYS)


def upgrade() -> None:
    if not _applies():
        log.warning(
            "case_views_seed_skipped reason=APPLY_WORKFLOW_RELEASES_is_not_true "
            "seed_later=stamp_TASK_0003_and_upgrade_with_the_flag (until then every department "
            "user gets 404 no_case_view)"
        )
        return
    bind = op.get_bind()
    _restore_system_user(bind)
    for code, name, department, pattern, minutes in _TYPES:
        bind.execute(
            sa.text(
                "INSERT INTO config.task_type (created_by, updated_by, code, name, department, match_title, "
                "assign_within_minutes, repeat_every_minutes) VALUES (:s, :s, :c, :n, :d, :m, :a, :r) "
                "ON CONFLICT (code) DO NOTHING"
            ),
            {
                "s": _SYS,
                "c": code,
                "n": name,
                "d": department,
                "m": pattern,
                "a": minutes,
                "r": _REPEAT_MINUTES,
            },
        )
    op.execute(
        "UPDATE runtime.task t SET task_type = (SELECT k.code FROM config.task_type k "
        "WHERE k.enabled AND k.department = split_part(t.for_role, '.', 1) "
        "AND t.title LIKE k.match_title ORDER BY length(k.match_title) DESC, k.code LIMIT 1) "
        "WHERE t.task_type IS NULL AND t.for_user_type = 'internal' "
        "AND t.status IN ('open', 'in_progress') "
        "AND split_part(t.for_role, '.', 1) IN ('credit', 'mdm', 'gpo', 'technology', 'customer_success')"
    )
    for code, name in _NAMES.items():
        if bind.execute(
            sa.text("SELECT 1 FROM config.case_view_template WHERE code = :c"), {"c": code}
        ).first():
            continue
        bind.execute(
            sa.text(
                "INSERT INTO config.case_view_template (created_by, updated_by, code, version_no, status, name, "
                "department, header_fields, published_at, published_by) VALUES (:s, :s, :c, 1, 'published', :n, "
                ":c, CAST(:h AS jsonb), now(), :s)"
            ),
            {"s": _SYS, "c": code, "n": f"{name} case view", "h": _HEADER},
        )
        for role in (f"{code}.team_lead", f"{code}.specialist"):
            bind.execute(
                sa.text(
                    "INSERT INTO config.case_view_role (created_by, updated_by, role, template_code) "
                    "VALUES (:s, :s, :r, :c) ON CONFLICT (role) DO NOTHING"
                ),
                {"s": _SYS, "r": role, "c": code},
            )
        for position, key in enumerate(_FIELDS.get(code, []), start=1):
            inserted = bind.execute(
                sa.text(
                    "INSERT INTO config.case_view_field (created_by, updated_by, template_uid, data_field_uid, position) "
                    "SELECT :s, :s, t.uid, f.uid, :p FROM config.case_view_template t, config.data_field f "
                    "WHERE t.code = :c AND t.version_no = 1 AND f.field_key = :k "
                    "AND f.sensitivity IN ('public', 'internal') AND NOT f.is_pii "
                    "ON CONFLICT (template_uid, data_field_uid) DO NOTHING"
                ),
                {"s": _SYS, "c": code, "k": key, "p": position},
            )
            if inserted.rowcount == 0:
                # missing (the release that creates it has not run), personal, or too sensitive
                log.warning("case_view_field_skipped department=%s field_key=%s", code, key)


def downgrade() -> None:
    """Nothing: a published view may have been edited since."""
