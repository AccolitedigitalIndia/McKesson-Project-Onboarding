"""The matrix module and migration 0011's frozen copy must say the same thing, and the matrix must
match the grid of the requirement document (page 5)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

from mckesson_db.permission_matrix import ACTIONS, GRID_ROLES, ROLE_DESCRIPTIONS, ROLES

MIGRATION = (
    Path(__file__).resolve().parents[1] / "migrations" / "versions" / "0011_permission_matrix.py"
)

# Roles added by ROLE_0001 after the grid; ROLE_0002 maps the former credit.team_lead set to them.
FORMER_CREDIT_TEAM_LEAD = {
    "queue.view_own",
    "queue.view_team",
    "signoff.business_unit",
    "task.reassign",
    "validation.override",
    "case.view_cross_team",
}
NEW_ROLES = {"sales.account_manager", "customer_success.specialist", "technology.specialist"}

# The document's grid, transcribed: action -> the grid roles that may do it.
GRID: dict[str, set[str]] = {
    "queue.view_own": set(GRID_ROLES),
    "queue.view_team": {"onboarding.team_lead", "portal.admin"},
    "document.review": {"onboarding.specialist", "onboarding.team_lead"},
    "signoff.business_unit": {
        "credit.specialist",
        "mdm.specialist",
        "gpo.specialist",
    },
    "task.reassign": {"onboarding.team_lead", "portal.admin"},
    "envelope.void_request": {"onboarding.specialist", "onboarding.team_lead"},
    "envelope.void_approve": {"onboarding.team_lead", "portal.admin"},
    "validation.override": {"onboarding.team_lead", "portal.admin"},
    "configurator.access": {"portal.admin"},
    "roles.manage": {"portal.admin"},
    "case.view_cross_team": {"onboarding.team_lead", "portal.admin"},
    "invitation.resend": {"onboarding.specialist", "onboarding.team_lead", "portal.admin"},
}


def _migration() -> ModuleType:
    spec = importlib.util.spec_from_file_location("migration_0011", MIGRATION)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ROLE_0003 renames the customer permission that 0011 seeded as wizard.access.
RENAMED = {"wizard.access": "access.send_invitation"}


def test_the_migration_holds_the_same_permissions_as_the_matrix_module() -> None:
    frozen = {RENAMED.get(code, code): desc for code, desc in _migration()._PERMISSIONS.items()}
    assert frozen == ACTIONS


def test_the_migration_holds_the_same_roles_as_the_matrix_module() -> None:
    frozen = {
        name: (desc, frozenset(RENAMED.get(c, c) for c in codes))
        for name, (desc, codes) in _migration()._ROLES.items()
    }
    # 0011 seeded credit.team_lead, which ROLE_0001 removes and the module no longer has; the roles
    # ROLE_0001 adds are not in 0011 and hold the former credit.team_lead set. Everything else is
    # identical.
    assert set(frozen) - set(ROLES) == {"credit.team_lead"}
    assert set(ROLES) - set(frozen) == NEW_ROLES
    assert all(ROLES[name] == FORMER_CREDIT_TEAM_LEAD for name in NEW_ROLES)
    assert {n: v for n, v in frozen.items() if n in ROLES} == {
        name: (ROLE_DESCRIPTIONS[name], ROLES[name]) for name in frozen if name in ROLES
    }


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
    assert ROLES["primary"] == ROLES["secondary"] == {"access.send_invitation"}


def test_staff_roles_never_hold_the_customer_permission() -> None:
    for role in GRID_ROLES:
        assert "access.send_invitation" not in ROLES[role]


def test_customers_hold_no_staff_permission() -> None:
    staff_codes = set(ACTIONS) - {"access.send_invitation"}
    assert not (ROLES["primary"] | ROLES["secondary"]) & staff_codes


def test_migration_role_0002_holds_the_same_set_as_the_matrix_module() -> None:
    path = MIGRATION.with_name("ROLE_0002_team_lead_permissions.py")
    spec = importlib.util.spec_from_file_location("migration_role_0002", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert set(module._ROLES) == NEW_ROLES
    for role in module._ROLES:
        assert set(module._CODES) == ROLES[role]


def test_migration_role_0003_holds_the_same_set_as_the_matrix_module() -> None:
    path = MIGRATION.with_name("ROLE_0003_customer_access_permission.py")
    spec = importlib.util.spec_from_file_location("migration_role_0003", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert set(module._ROLES) == {"primary", "secondary"}
    for role in module._ROLES:
        assert set(module._CODES) == ROLES[role]
    # what it takes back is exactly what ROLE_0002 gave (the two frozen copies agree)
    assert set(module._STAFF_ROLES) == NEW_ROLES
    assert set(module._STAFF_CODES) == FORMER_CREDIT_TEAM_LEAD
