"""The matrix module and migration 0010's frozen copy must say the same thing, and the matrix must
match the grid of the requirement document (page 5)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

from mckesson_db.permission_matrix import ACTIONS, GRID_ROLES, ROLE_DESCRIPTIONS, ROLES

MIGRATION = (
    Path(__file__).resolve().parents[2] / "migrations" / "versions" / "0010_permission_matrix.py"
)

# The document's grid, transcribed: action -> the grid roles that may do it.
GRID: dict[str, set[str]] = {
    "queue.view_own": set(GRID_ROLES),
    "queue.view_team": {"onboarding.team_lead", "credit.team_lead", "portal.admin"},
    "document.review": {"onboarding.specialist", "onboarding.team_lead"},
    "signoff.business_unit": {
        "credit.specialist",
        "credit.team_lead",
        "mdm.specialist",
        "gpo.specialist",
    },
    "task.reassign": {"onboarding.team_lead", "credit.team_lead", "portal.admin"},
    "envelope.void_request": {"onboarding.specialist", "onboarding.team_lead"},
    "envelope.void_approve": {"onboarding.team_lead", "portal.admin"},
    "validation.override": {"onboarding.team_lead", "credit.team_lead", "portal.admin"},
    "configurator.access": {"portal.admin"},
    "roles.manage": {"portal.admin"},
    "case.view_cross_team": {"onboarding.team_lead", "credit.team_lead", "portal.admin"},
    "invitation.resend": {"onboarding.specialist", "onboarding.team_lead", "portal.admin"},
}


def _migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("migration_0010", MIGRATION)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_migration_holds_the_same_permissions_as_the_matrix_module() -> None:
    assert _migration()._PERMISSIONS == ACTIONS


def test_the_migration_holds_the_same_roles_as_the_matrix_module() -> None:
    frozen = {name: (desc, frozenset(codes)) for name, (desc, codes) in _migration()._ROLES.items()}
    assert frozen == {name: (ROLE_DESCRIPTIONS[name], codes) for name, codes in ROLES.items()}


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
