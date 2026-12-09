"""The matrix module and the migrations' frozen copy (0011, changed by CCD_0001 and CCD_0002) must
say the same thing, and the matrix must match the grid of the requirement document (page 5), with
Sales / Account Manager in the place of the Credit / Underwriting Team Lead (MPL-943)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

from mckesson_db.permission_matrix import ACTIONS, GRID_ROLES, ROLE_DESCRIPTIONS, ROLES

VERSIONS = Path(__file__).resolve().parents[2] / "migrations" / "versions"
MIGRATION = VERSIONS / "0011_permission_matrix.py"
ROLE_CHANGE = VERSIONS / "CCD_0001_sales_account_manager_role.py"
CASE_ACTIONS = VERSIONS / "CCD_0002_case_action_permissions.py"

# The document's grid, transcribed: action -> the grid roles that may do it.
GRID: dict[str, set[str]] = {
    "queue.view_own": set(GRID_ROLES),
    "queue.view_team": {"onboarding.team_lead", "portal.admin"},
    "document.review": {"onboarding.specialist", "onboarding.team_lead"},
    "signoff.business_unit": {"credit.specialist", "mdm.specialist", "gpo.specialist"},
    "task.reassign": {"onboarding.team_lead", "portal.admin"},
    "envelope.void_request": {"onboarding.specialist", "onboarding.team_lead"},
    "envelope.void_approve": {"onboarding.team_lead", "portal.admin"},
    "validation.override": {"onboarding.team_lead", "portal.admin"},
    "configurator.access": {"portal.admin"},
    "roles.manage": {"portal.admin"},
    "case.view_cross_team": {"onboarding.team_lead", "portal.admin"},
    "invitation.resend": {"onboarding.specialist", "onboarding.team_lead", "portal.admin"},
    # Not in the document: the two Command Center actions (CCD_0002), held by the roles that take
    # them on the dashboard today.
    "case.release": {"sales.account_manager"},
    "case.pickup_handoff": {"mdm.specialist"},
}


def _migration(path: Path = MIGRATION) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"migration_{path.stem[:8]}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_migration_holds_the_same_permissions_as_the_matrix_module() -> None:
    """0011's codes, plus the two CCD_0002 adds."""
    seeded = {**_migration()._PERMISSIONS, **_migration(CASE_ACTIONS)._PERMISSIONS}
    assert seeded == ACTIONS


def test_the_migration_holds_the_same_roles_as_the_matrix_module() -> None:
    """0011's roles, with CCD_0001's change applied (one role added, one retired) and the codes
    CCD_0002 gives."""
    change = _migration(ROLE_CHANGE)
    seeded = {**_migration()._ROLES, **change._ADDED_ROLES}
    for retired in change._REMOVED_ROLES:
        del seeded[retired]
    grants = _migration(CASE_ACTIONS)._GRANTS
    frozen = {
        name: (desc, frozenset(codes) | frozenset(grants.get(name, ())))
        for name, (desc, codes) in seeded.items()
    }
    assert frozen == {name: (ROLE_DESCRIPTIONS[name], codes) for name, codes in ROLES.items()}


def test_ccd_0001_retires_exactly_what_0011_seeded_for_the_credit_team_lead() -> None:
    """Its downgrade puts the role back as 0011 made it."""
    change = _migration(ROLE_CHANGE)
    for name, (description, codes) in change._REMOVED_ROLES.items():
        assert _migration()._ROLES[name] == (description, codes)


def test_sales_holds_its_own_queue_and_the_credit_team_lead_is_gone() -> None:
    assert ROLES["sales.account_manager"] == {"queue.view_own", "case.release"}
    assert "credit.team_lead" not in ROLES
    assert "credit.team_lead" not in GRID_ROLES


def test_every_role_holds_only_known_permissions() -> None:
    for role, codes in ROLES.items():
        assert codes <= set(ACTIONS), f"{role} holds an unknown code"


def test_the_matrix_matches_the_documents_grid() -> None:
    """Each grid role holds exactly the grid's actions for it (portal.admin's older codes are
    outside the grid and not part of this module)."""
    for role in GRID_ROLES:
        expected = {action for action, roles in GRID.items() if role in roles}
        assert ROLES[role] == expected, f"{role} differs from the grid"


def test_a_customers_role_does_not_change_their_access() -> None:
    assert ROLES["primary"] == ROLES["secondary"] == {"wizard.access"}


def test_staff_roles_never_hold_the_customer_permission() -> None:
    for role in GRID_ROLES:
        assert "wizard.access" not in ROLES[role]


def test_customers_hold_no_staff_permission() -> None:
    staff_codes = set(ACTIONS) - {"wizard.access"}
    assert not (ROLES["primary"] | ROLES["secondary"]) & staff_codes


def test_the_case_actions_are_given_only_to_roles_that_exist() -> None:
    """CCD_0002 adds codes to roles; it creates none."""
    grants = _migration(CASE_ACTIONS)._GRANTS
    assert set(grants) <= set(ROLES)
    for codes in grants.values():
        assert set(codes) <= set(_migration(CASE_ACTIONS)._PERMISSIONS)
