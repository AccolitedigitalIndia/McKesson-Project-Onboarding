"""The permission matrix: which role may do which action (Epic E5, page 5 of the requirement doc).

This is the single readable definition of the PROPOSED matrix for the current role list. Migration
0011 seeded a frozen copy of an earlier version (migrations never import application code), and a
test compares the two. Migration ROLE_0001 then removed every permission mapping and the role
credit.team_lead; ROLE_0002 then mapped the former credit.team_lead set to the three roles it added;
ROLE_0003 took that back and gave primary and secondary access.send_invitation; CCD_0002 then gave
sales.account_manager case.release; ROLE_0004 renamed the role sales.account_manager to bd.sales_ae
(the older migrations' frozen copies keep the name they ran with); ROLE_0005 then mapped the
two onboarding roles from the Release 1 sheet (for the Team Lead that includes queue.view_own,
queue.view_team, task.reassign and case.view_all_in_tenant), and PERM_0002 gave
onboarding.team_lead case.hold and case.cancel (codes PERM_0001 created).
Every other role holds nothing in the database until a mapping is applied; the role x action tests
of the services read the matrix from here and grant it themselves.

STATUS: PROPOSED. The requirement document says the matrix is "to be confirmed with function leads".
Nothing here is signed off yet.

* The roles of the document's grid keep their permissions. Roles it leaves out (Regulatory,
  and the MDM / GPO Team Leads) are NOT invented: until the function leads confirm them they hold
  nothing, and a role that holds nothing is denied everything (deny by default). ROLE_0001 added
  sales.account_manager (now bd.sales_ae, ROLE_0004), customer_success.specialist and
  technology.specialist, which hold what the former credit.team_lead held (ROLE_0002).
* One action is not in the document's grid (migration CCD_0002, MPL-943): ``case.release``
  ("Start onboarding", held by Sales Account Manager). The holder is a stand-in: in the workflow
  design a task's role is set in the configurator. When the workflow engine raises it as a task
  the holder comes from the task's role, and the code may move, be renamed or be dropped. There
  is no code for MDM picking up work: the workflow assigns it to the designated MDM person.
* Two more are not in the grid (migration PERM_0002, MPL-1064): ``case.hold`` and ``case.cancel``
  (the case action door's hold/resume and cancel), held by the Onboarding Team Lead. PERM_0001
  created them with ``document.upload``, which is not in this module yet (migration WF24_0001
  maps it to the customer roles, see the last bullet). In the database the Team Lead holds these
  two and what ROLE_0005 maps (ROLE_0001 emptied its 0011 set).
* ``portal.admin`` is the document's Admin. It already exists (migration 0008) and keeps the
  permissions that migration gave it (``onboarding.*``, ``rules.edit``); 0011 only adds to it.
* Customer contacts: the document says a customer's role (primary, signer, financial) does not
  change access, so ``primary`` and ``secondary`` hold exactly the same permissions here. In the
  database they now differ: migration WF24_0001 (Flow v2.4 external personas, proposed, pending
  sign-off) also maps ``onboarding.view``, ``document.upload`` and ``task.complete_own`` to both,
  ``document.sign`` to ``primary`` only, and permissions to five other customer roles. ``ROLES``
  below lists only the older mappings; ``itests/test_roles_at_head.py`` has the list at head.
"""

from __future__ import annotations

# permission code -> description (the 12 actions of the grid, the Command Center action, the case
# door's hold and cancel, plus the customer wizard)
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
    "case.hold": "Place a document or a case on hold",  # PERM_0001 / PERM_0002
    "case.cancel": "Cancel a case",  # PERM_0001 / PERM_0002
    "access.send_invitation": "Use the customer onboarding wizard (own customer only)",
}

# What the credit.team_lead role held (it is no longer a role): given to the three roles with no
# team lead of their own.
_FORMER_CREDIT_TEAM_LEAD: frozenset[str] = frozenset(
    {
        "queue.view_own",
        "queue.view_team",
        "signoff.business_unit",
        "task.reassign",
        "validation.override",
        "case.view_cross_team",
    }
)

# role (auth_group.group_name) -> permission codes added by migration 0011, plus the case
# actions of CCD_0002 and PERM_0002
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
    )
    | {"case.hold", "case.cancel"},  # PERM_0002
    "credit.specialist": frozenset({"queue.view_own", "signoff.business_unit"}),
    "mdm.specialist": frozenset({"queue.view_own", "signoff.business_unit"}),
    "gpo.specialist": frozenset({"queue.view_own", "signoff.business_unit"}),
    # Added after the document's grid (ROLE_0001, mapped by ROLE_0002): they have no team lead of
    # their own, so they hold what the former credit.team_lead role held.
    "bd.sales_ae": _FORMER_CREDIT_TEAM_LEAD | {"case.release"},  # CCD_0002
    "customer_success.specialist": _FORMER_CREDIT_TEAM_LEAD,
    "technology.specialist": _FORMER_CREDIT_TEAM_LEAD,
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
    "primary": frozenset({"access.send_invitation"}),
    "secondary": frozenset({"access.send_invitation"}),
}

ROLE_DESCRIPTIONS: dict[str, str] = {
    "onboarding.specialist": "Onboarding Specialist",
    "onboarding.team_lead": "Onboarding Team Lead",
    "credit.specialist": "Credit / Underwriting Specialist",
    "mdm.specialist": "MDM Specialist",
    "gpo.specialist": "GPO Specialist",
    "bd.sales_ae": "Sales Account Manager",
    "customer_success.specialist": "Customer Success Specialist",
    "technology.specialist": "Technology Specialist",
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
    "mdm.specialist",
    "gpo.specialist",
    "portal.admin",
)

# The customer-contact roles: the only external roles. Every other role is for staff.
EXTERNAL_ROLES: frozenset[str] = frozenset({"primary", "secondary"})


def role_type_of(role: str) -> str:
    """``auth_group.role_type`` for a role of this matrix (``external`` or ``internal``)."""
    return "external" if role in EXTERNAL_ROLES else "internal"


# ── visibility codes (migration VIS_0001) ─────────────────────────────────────────────────────
# Outside ACTIONS and ROLES on purpose: those are the product document's grid (the grid tests
# compare them exactly), like the codes of PERM_0001. The workflow runner's `app.visibility` reads
# this code from the caller's permissions instead of a list of role names.
#
# Not `case.view_cross_team` or `queue.view_team`: Sales, Technology, Customer Success and every
# department team lead hold those, and none of them sees every case.
VIEW_ALL_IN_TENANT = "case.view_all_in_tenant"

VISIBILITY_ACTIONS: dict[str, str] = {
    VIEW_ALL_IN_TENANT: "View every case and task of the tenants you belong to",
}

# role -> the visibility codes it holds: what `FULL_VIEW_ROLES` (departments.py) said before.
VISIBILITY_ROLES: dict[str, frozenset[str]] = {
    "onboarding.team_lead": frozenset({VIEW_ALL_IN_TENANT}),
    "portal.admin": frozenset({VIEW_ALL_IN_TENANT}),
}
