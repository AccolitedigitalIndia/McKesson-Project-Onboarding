# ruff: noqa: E501
"""Database migration (Alembic), not a test: applies this data change to the real database.

The permission matrix of Epic E5 (PROPOSED, to be confirmed with the function leads)

Adds the permission codes of the matrix grid, the staff roles that carry them, and the two
customer roles. It only adds: nothing 0008 seeded is removed, and every insert is guarded
(``ON CONFLICT DO NOTHING``) so it is safe to run on a database that already holds some of it.

* Permissions: the 12 actions of the grid (``roles.manage`` already exists) and ``wizard.access``
  for customer contacts.
* Staff roles: onboarding.specialist, onboarding.team_lead, credit.specialist, credit.team_lead,
  mdm.specialist, gpo.specialist; the existing ``portal.admin`` (the document's Admin) gets the
  new codes added to the ones it already has. Roles the document leaves out (Regulatory, MDM and
  GPO Team Leads) are not invented: they do not exist until the function leads confirm them.
* Customer roles: ``primary`` and ``secondary`` (session-core reads an external user's permissions
  from the groups of those names) with identical permissions, because the document says a
  customer's role does not change access.

The readable source is the permission_matrix module of the models package; this file holds a frozen copy (migrations
never import application code) and a test keeps the two identical.

Downgrade removes what this adds: the mappings, the new permissions, and the new roles unless a
person still holds one. A held role's row is kept (deleting it would fail), but its permissions
are removed with the mappings, so its holders lose that access until an administrator reassigns them.

Revision ID: 0011
Revises: 0010
"""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

# permission code -> description
_PERMISSIONS = {
    "queue.view_own": "View own case queue",
    "queue.view_team": "View team queue",
    "document.review": "Accept or reject a document",
    "signoff.business_unit": "Business unit sign-off",
    "task.reassign": "Reassign a task",
    "envelope.void_request": "Request to void an envelope",
    "envelope.void_approve": "Approve voiding an envelope",
    "validation.override": "Override a validation",
    "configurator.access": "Access the CX Configurator",
    "roles.manage": "Create and change roles, their permissions and who holds them",
    "case.view_cross_team": "View all cases (cross-team)",
    "invitation.resend": "Resend an invitation or verification code",
    "wizard.access": "Use the customer onboarding wizard (own customer only)",
}

# role -> (description, permission codes this migration adds to it)
_ROLES = {
    "onboarding.specialist": (
        "Onboarding Specialist",
        ["queue.view_own", "document.review", "envelope.void_request", "invitation.resend"],
    ),
    "onboarding.team_lead": (
        "Onboarding Team Lead",
        [
            "queue.view_own",
            "queue.view_team",
            "document.review",
            "task.reassign",
            "envelope.void_request",
            "envelope.void_approve",
            "validation.override",
            "case.view_cross_team",
            "invitation.resend",
        ],
    ),
    "credit.specialist": (
        "Credit / Underwriting Specialist",
        ["queue.view_own", "signoff.business_unit"],
    ),
    "credit.team_lead": (
        "Credit / Underwriting Team Lead",
        [
            "queue.view_own",
            "queue.view_team",
            "signoff.business_unit",
            "task.reassign",
            "validation.override",
            "case.view_cross_team",
        ],
    ),
    "mdm.specialist": ("MDM Specialist", ["queue.view_own", "signoff.business_unit"]),
    "gpo.specialist": ("GPO Specialist", ["queue.view_own", "signoff.business_unit"]),
    "portal.admin": (
        "Portal administrator",
        [
            "queue.view_own",
            "queue.view_team",
            "task.reassign",
            "envelope.void_approve",
            "validation.override",
            "configurator.access",
            "roles.manage",
            "case.view_cross_team",
            "invitation.resend",
        ],
    ),
    "primary": ("Customer contact (primary)", ["wizard.access"]),
    "secondary": ("Customer contact (secondary)", ["wizard.access"]),
}

# Roles that did not exist before this migration: the only ones the downgrade may remove.
_NEW_ROLES = [name for name in _ROLES if name != "portal.admin"]

# Permissions that did not exist before this migration (roles.manage came with 0008).
_NEW_PERMISSIONS = [code for code in _PERMISSIONS if code != "roles.manage"]


def upgrade() -> None:
    bind = op.get_bind()
    for code, description in _PERMISSIONS.items():
        bind.execute(
            sa.text(
                "INSERT INTO onboard.auth_permission (code, description) VALUES (:c, :d) "
                "ON CONFLICT (code) DO NOTHING"
            ),
            {"c": code, "d": description},
        )
    for name, (description, codes) in _ROLES.items():
        bind.execute(
            sa.text(
                "INSERT INTO onboard.auth_group (group_name, description) VALUES (:n, :d) "
                "ON CONFLICT (group_name) DO NOTHING"
            ),
            {"n": name, "d": description},
        )
        for code in codes:
            bind.execute(
                sa.text(
                    "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
                    "SELECT g.uid, p.uid FROM onboard.auth_group g, onboard.auth_permission p "
                    "WHERE g.group_name = :n AND p.code = :c "
                    "ON CONFLICT (group_uid, permission_uid) DO NOTHING"
                ),
                {"n": name, "c": code},
            )


def downgrade() -> None:
    bind = op.get_bind()
    # The mappings this migration added (portal.admin keeps what 0008 gave it).
    for name, (_, codes) in _ROLES.items():
        for code in codes:
            if name == "portal.admin" and code == "roles.manage":
                continue  # 0008 seeded this one
            bind.execute(
                sa.text(
                    "DELETE FROM onboard.auth_group_permission WHERE group_uid IN "
                    "(SELECT uid FROM onboard.auth_group WHERE group_name = :n) AND permission_uid IN "
                    "(SELECT uid FROM onboard.auth_permission WHERE code = :c)"
                ),
                {"n": name, "c": code},
            )
    for name in _NEW_ROLES:
        # A role somebody still holds keeps its row (deleting it would fail), but the loop above has
        # already removed its permissions, so its holders lose that access.
        bind.execute(
            sa.text(
                "DELETE FROM onboard.auth_group WHERE group_name = :n AND NOT EXISTS "
                "(SELECT 1 FROM onboard.user_group ug WHERE ug.group_uid = auth_group.uid) "
                "AND NOT EXISTS (SELECT 1 FROM onboard.auth_group_permission gp "
                "WHERE gp.group_uid = auth_group.uid)"
            ),
            {"n": name},
        )
    for code in _NEW_PERMISSIONS:
        bind.execute(
            sa.text(
                "DELETE FROM onboard.auth_permission WHERE code = :c AND NOT EXISTS "
                "(SELECT 1 FROM onboard.auth_group_permission gp WHERE gp.permission_uid = auth_permission.uid)"
            ),
            {"c": code},
        )
