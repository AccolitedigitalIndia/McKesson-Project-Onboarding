"""Database migration (Alembic), not a test: applies this data change to the real database.

Role permissions of the Release 1 permissions sheet
(``OnBoard_Release1_Permissions_List_updated.xlsx``)
that no earlier migration mapped. ROLE_0001 removed every mapping, ROLE_0002/ROLE_0003/TASK_0001
and CCD_0002 gave some back; this adds the rest for the roles that exist:

* ``onboarding.specialist``: ``queue.view_own``, ``document.review``, ``envelope.void_request``,
  ``invitation.resend``.
* ``onboarding.team_lead``: those four plus ``queue.view_team``, ``task.reassign``,
  ``envelope.void_approve``, ``validation.override``, ``case.view_cross_team`` and
  ``case.view_all_in_tenant``. The last is not in the sheet: VIS_0001 maps it to this role only if
  the role already holds something, and the role held nothing then, so without it the runner (which
  reads that permission, not the role name) would show the new team lead only its own cases.
* ``credit.team_lead``: ``validation.override`` and ``case.view_cross_team``.

Not here, on purpose:
* ``document.review`` for ``credit.specialist`` and ``gpo.specialist``: the sheet says "not in dev
  seed" and the product grid (``permission_matrix.GRID``) gives it to the onboarding roles only.
* ``bd.sales_ae``: SALES_0001 already gives it ``queue.view_own``.
* ``portal.admin``: PWLOGIN_0002 maps it in dev, QA and local only; production stays unmapped.
* The Regulatory roles (SCS pilot only) do not exist in the database and are not created here.
* The MDM and GPO team leads already hold what the sheet proposes (TASK_0001).
* ``edit for customer``, ``validate GPO packet`` and ``build SAP account`` have no permission code.

The upgrade only adds (``ON CONFLICT DO NOTHING``) and lists only mappings no earlier migration
made, so the downgrade removes these. The one exception is ``case.view_all_in_tenant`` on the
onboarding team lead: where VIS_0001 mapped it (the role held something then) the downgrade takes it
away too, as VIS_0001's own downgrade would. A role or permission that does not exist stops the
upgrade, so nothing is half applied. The matrix is still pending sign-off by the function leads.

Revision ID: ROLE_0005
Revises: ASSIGN_0001
"""

import logging

import sqlalchemy as sa
from alembic import op

revision = "ROLE_0005"
down_revision = "ASSIGN_0001"
branch_labels = None
depends_on = None

_log = logging.getLogger("alembic.runtime.migration")

VIEW_ALL_IN_TENANT = "case.view_all_in_tenant"  # created by VIS_0001

_ONBOARDING_SPECIALIST = [
    "queue.view_own",
    "document.review",
    "envelope.void_request",
    "invitation.resend",
]

# role -> codes this migration maps (frozen: migrations never import application code)
_MAPPING: dict[str, list[str]] = {
    "onboarding.specialist": _ONBOARDING_SPECIALIST,
    "onboarding.team_lead": _ONBOARDING_SPECIALIST
    + [
        "queue.view_team",
        "task.reassign",
        "envelope.void_approve",
        "validation.override",
        "case.view_cross_team",
        VIEW_ALL_IN_TENANT,
    ],
    "credit.team_lead": ["validation.override", "case.view_cross_team"],
}

_PAIRS = [(role, code) for role, codes in _MAPPING.items() for code in codes]


def _require(bind: sa.engine.Connection) -> None:
    roles = sorted(_MAPPING)
    codes = sorted({code for _, code in _PAIRS})
    found_roles = {
        r[0]
        for r in bind.execute(
            sa.text("SELECT group_name FROM onboard.auth_group WHERE group_name = ANY(:r)"),
            {"r": roles},
        )
    }
    found_codes = {
        r[0]
        for r in bind.execute(
            sa.text("SELECT code FROM onboard.auth_permission WHERE code = ANY(:c)"),
            {"c": codes},
        )
    }
    missing = sorted(set(roles) - found_roles) + sorted(set(codes) - found_codes)
    if missing:
        raise ValueError(f"ROLE_0005: not in the database: {', '.join(missing)}")


def upgrade() -> None:
    bind = op.get_bind()
    _require(bind)
    added = 0
    for role, code in _PAIRS:
        result = bind.execute(
            sa.text(
                "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
                "SELECT g.uid, p.uid FROM onboard.auth_group g, onboard.auth_permission p "
                "WHERE g.group_name = :n AND p.code = :c "
                "ON CONFLICT (group_uid, permission_uid) DO NOTHING"
            ),
            {"n": role, "c": code},
        )
        added += result.rowcount
    _log.info("role_permissions_mapped added=%d of=%d", added, len(_PAIRS))


def downgrade() -> None:
    bind = op.get_bind()
    removed = 0
    for role, code in _PAIRS:
        result = bind.execute(
            sa.text(
                "DELETE FROM onboard.auth_group_permission gp USING onboard.auth_group g, "
                "onboard.auth_permission p WHERE gp.group_uid = g.uid "
                "AND gp.permission_uid = p.uid "
                "AND g.group_name = :n AND p.code = :c"
            ),
            {"n": role, "c": code},
        )
        removed += result.rowcount
    _log.info("role_permissions_unmapped removed=%d of=%d", removed, len(_PAIRS))
