"""The permission matrix: which role may do which action (Epic E5, page 5 of the requirement doc).

This is the single readable definition. Migrations 0011, CCD_0001 and CCD_0002 seed a frozen copy
of it (migrations never import application code), and a test keeps them identical, so changing the
matrix means changing both on purpose. The role x action tests of the services read it from here.

STATUS: PROPOSED. The requirement document says the matrix is "to be confirmed with function leads".
Nothing here is signed off yet.

* Only the roles in the document's grid are defined. Roles the document leaves out (Regulatory,
  and the MDM / GPO Team Leads) are NOT invented: until the function leads confirm them they hold
  nothing, and a role that holds nothing is denied everything (deny by default).
* Sales / Account Manager (``sales.account_manager``) takes the place of the document's
  Credit / Underwriting Team Lead column (migration CCD_0001, MPL-943): the Command Center has a
  dashboard for Sales and none for a Credit Team Lead. ``credit.team_lead`` no longer exists.
* Two actions are not in the document's grid (migration CCD_0002, MPL-943): ``case.release``
  ("Start onboarding", held by Sales / Account Manager) and ``case.pickup_handoff`` (held by the
  MDM Specialist). The launch confirmation belongs to Sales / Account Manager: where the workflow
  design names Sales Ops for that task, its queue maps to ``sales.account_manager``. When the
  workflow engine raises these as tasks the role comes from the task's queue, and the two codes
  may be renamed at integration to match the engine's.
* ``portal.admin`` is the document's Admin. It already exists (migration 0008) and keeps the
  permissions that migration gave it (``onboarding.*``, ``rules.edit``); 0011 only adds to it.
* Customer contacts: the document says a customer's role (primary, signer, financial) does not
  change access, so ``primary`` and ``secondary`` hold exactly the same permissions.
"""

from __future__ import annotations

# permission code -> description (the 12 actions of the grid, the two Command Center actions, plus
# the customer wizard)
ACTIONS: dict[str, str] = {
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
    "case.release": "Release a case to onboarding (Start onboarding)",
    "case.pickup_handoff": "Pick up a handoff",
    "wizard.access": "Use the customer onboarding wizard (own customer only)",
}

# role (auth_group.group_name) -> permission codes added by migrations 0011, CCD_0001 and CCD_0002
ROLES: dict[str, frozenset[str]] = {
    "onboarding.specialist": frozenset(
        {"queue.view_own", "document.review", "envelope.void_request", "invitation.resend"}
    ),
    "onboarding.team_lead": frozenset(
        {
            "queue.view_own",
            "queue.view_team",
            "document.review",
            "task.reassign",
            "envelope.void_request",
            "envelope.void_approve",
            "validation.override",
            "case.view_cross_team",
            "invitation.resend",
        }
    ),
    "credit.specialist": frozenset({"queue.view_own", "signoff.business_unit"}),
    "sales.account_manager": frozenset({"queue.view_own", "case.release"}),
    "mdm.specialist": frozenset({"queue.view_own", "signoff.business_unit", "case.pickup_handoff"}),
    "gpo.specialist": frozenset({"queue.view_own", "signoff.business_unit"}),
    # The document's Admin. Exists since 0008; these are what 0011 adds to it.
    "portal.admin": frozenset(
        {
            "queue.view_own",
            "queue.view_team",
            "task.reassign",
            "envelope.void_approve",
            "validation.override",
            "configurator.access",
            "roles.manage",
            "case.view_cross_team",
            "invitation.resend",
        }
    ),
    # Customer contacts: the same access whatever their role in the customer.
    "primary": frozenset({"wizard.access"}),
    "secondary": frozenset({"wizard.access"}),
}

ROLE_DESCRIPTIONS: dict[str, str] = {
    "onboarding.specialist": "Onboarding Specialist",
    "onboarding.team_lead": "Onboarding Team Lead",
    "credit.specialist": "Credit / Underwriting Specialist",
    "sales.account_manager": "Sales / Account Manager",
    "mdm.specialist": "MDM Specialist",
    "gpo.specialist": "GPO Specialist",
    "portal.admin": "Portal administrator",
    "primary": "Customer contact (primary)",
    "secondary": "Customer contact (secondary)",
}

# The columns of the grid, in its order (Sales in the Credit Team Lead's place), for the tests and
# for review.
GRID_ROLES: tuple[str, ...] = (
    "onboarding.specialist",
    "onboarding.team_lead",
    "credit.specialist",
    "sales.account_manager",
    "mdm.specialist",
    "gpo.specialist",
    "portal.admin",
)
