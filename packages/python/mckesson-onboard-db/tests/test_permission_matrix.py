"""The matrix module and the migrations' frozen copies (0011, ROLE_0002, ROLE_0003, CCD_0002,
PERM_0001, PERM_0002 and PERM_0003)
must say the same thing, and the matrix must match the grid of the requirement document (page 5)."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

from mckesson_db.permission_matrix import ACTIONS, GRID_ROLES, ROLE_DESCRIPTIONS, ROLES

VERSIONS = Path(__file__).resolve().parents[1] / "migrations" / "versions"
MIGRATION = VERSIONS / "0011_permission_matrix.py"
CASE_ACTIONS = VERSIONS / "CCD_0002_case_action_permissions.py"

# The Command Center action CCD_0002 adds (not in 0011, not in ROLE_0002).
CASE_ACTION_CODES = frozenset({"case.release"})
HOLD_CANCEL = VERSIONS / "PERM_0002_team_lead_hold_cancel.py"
# The case door's codes: PERM_0001 creates them, PERM_0002 gives them to the Team Lead.
PERM_0002_CODES = frozenset({"case.hold", "case.cancel"})
QUEUE_REASSIGN = VERSIONS / "PERM_0003_team_lead_queue_reassign.py"
# Part of the Team Lead's 0011 set that PERM_0003 maps again (ROLE_0001 had emptied it).
PERM_0003_CODES = frozenset({"queue.view_own", "queue.view_team", "task.reassign"})
# Every code added after 0011 and ROLE_0002.
LATER_CODES = CASE_ACTION_CODES | PERM_0002_CODES

# Roles added by ROLE_0001 after the grid; ROLE_0002 maps the former credit.team_lead set to them.
FORMER_CREDIT_TEAM_LEAD = {
    "queue.view_own",
    "queue.view_team",
    "signoff.business_unit",
    "task.reassign",
    "validation.override",
    "case.view_cross_team",
}
NEW_ROLES = {"bd.sales_ae", "customer_success.specialist", "technology.specialist"}

# Roles renamed after the migrations that hold a frozen copy ran: name then -> name now (ROLE_0004).
RENAMED = {"sales.account_manager": "bd.sales_ae"}


def _now(role: str) -> str:
    """A role's name today, given the name an earlier migration knew it by."""
    return RENAMED.get(role, role)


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
    # Not in the document: the Command Center action (CCD_0002), held by the role that takes it
    # on the dashboard today.
    "case.release": {"bd.sales_ae"},
    # Not in the document either: the case door's hold and cancel (PERM_0002), the Team Lead's.
    "case.hold": {"onboarding.team_lead"},
    "case.cancel": {"onboarding.team_lead"},
}


def _migration(path: Path = MIGRATION) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"migration_{path.stem[:8]}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ROLE_0003 renames the customer permission that 0011 seeded as wizard.access.
RENAMED_CODES = {"wizard.access": "access.send_invitation"}


def test_the_migration_holds_the_same_permissions_as_the_matrix_module() -> None:
    """0011's codes (wizard.access under its name since ROLE_0003), plus the one CCD_0002 adds and
    the two of PERM_0001 that PERM_0002 maps (its document.upload is not in the module yet)."""
    seeded = {
        RENAMED_CODES.get(code, code): desc for code, desc in _migration()._PERMISSIONS.items()
    }
    perm_0001 = _migration(VERSIONS / "PERM_0001_upload_cancel_hold_permissions.py")._PERMISSIONS
    hold_cancel = {c: d for c, d in perm_0001.items() if c in PERM_0002_CODES}
    assert {**seeded, **_migration(CASE_ACTIONS)._PERMISSIONS, **hold_cancel} == ACTIONS


def test_the_migration_holds_the_same_roles_as_the_matrix_module() -> None:
    # The case actions are CCD_0002's and PERM_0002's, not 0011's or ROLE_0002's: leave them out.
    roles = {name: codes - LATER_CODES for name, codes in ROLES.items()}
    frozen = {
        name: (desc, frozenset(RENAMED_CODES.get(c, c) for c in codes))
        for name, (desc, codes) in _migration()._ROLES.items()
    }
    # 0011 seeded credit.team_lead, which ROLE_0001 removes and the module no longer has; the roles
    # ROLE_0001 adds are not in 0011 and hold the former credit.team_lead set. Everything else is
    # identical.
    assert set(frozen) - set(ROLES) == {"credit.team_lead"}
    assert set(ROLES) - set(frozen) == NEW_ROLES
    assert all(roles[name] == FORMER_CREDIT_TEAM_LEAD for name in NEW_ROLES)
    assert {n: v for n, v in frozen.items() if n in ROLES} == {
        name: (ROLE_DESCRIPTIONS[name], roles[name]) for name in frozen if name in ROLES
    }


def test_sales_may_release_a_case_and_the_credit_team_lead_is_gone() -> None:
    """Sales holds the former team-lead set (ROLE_0002) and "Start onboarding" (CCD_0002)."""
    assert ROLES["bd.sales_ae"] == FORMER_CREDIT_TEAM_LEAD | {"case.release"}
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
    assert {_now(r) for r in module._ROLES} == NEW_ROLES
    for role in module._ROLES:
        assert set(module._CODES) == ROLES[_now(role)] - CASE_ACTION_CODES


def test_migration_role_0003_holds_the_same_set_as_the_matrix_module() -> None:
    module = _migration(VERSIONS / "ROLE_0003_customer_access_permission.py")
    assert set(module._ROLES) == {"primary", "secondary"}
    for role in module._ROLES:
        assert set(module._CODES) == ROLES[role]
    # what it takes back is exactly what ROLE_0002 gave (the two frozen copies agree); it ran
    # before ROLE_0004, so it names the Sales role as it was then.
    assert {_now(r) for r in module._STAFF_ROLES} == NEW_ROLES
    assert set(module._STAFF_CODES) == FORMER_CREDIT_TEAM_LEAD


def test_ccd_0002_gives_only_what_the_matrix_module_gives() -> None:
    """It maps a code to a role only where the module does, and creates no role."""
    module = _migration(CASE_ACTIONS)
    assert set(module._PERMISSIONS) == CASE_ACTION_CODES
    for role, codes in module._GRANTS.items():
        assert set(codes) <= ROLES[_now(role)] & CASE_ACTION_CODES, role
    # It ran before ROLE_0004, so it names the role as it was then.
    assert module._GRANTS == {"sales.account_manager": ["case.release"]}


def test_perm_0002_gives_only_what_the_matrix_module_gives() -> None:
    """The Team Lead's hold and cancel: the only mapping PERM_0002 makes, and the module's."""
    module = _migration(HOLD_CANCEL)
    assert set(module._CODES) == PERM_0002_CODES
    assert PERM_0002_CODES <= ROLES[module._GROUP]
    assert [r for r, codes in ROLES.items() if codes & PERM_0002_CODES] == [module._GROUP]


def test_perm_0003_gives_back_part_of_the_team_leads_0011_set() -> None:
    """The Team Lead's view and reassign codes: already its own in the module and in 0011's
    frozen copy (they are not new codes), mapped again by PERM_0003, right after PERM_0002."""
    module = _migration(QUEUE_REASSIGN)
    assert set(module._CODES) == PERM_0003_CODES
    assert module._GROUP == "onboarding.team_lead"
    assert PERM_0003_CODES <= ROLES[module._GROUP] - LATER_CODES
    _desc, frozen_codes = _migration()._ROLES[module._GROUP]
    assert PERM_0003_CODES <= set(frozen_codes)
    assert module.down_revision == "PERM_0002"


def test_role_0004_renames_the_role_the_matrix_module_names() -> None:
    module = _migration(VERSIONS / "ROLE_0004_rename_sales_role.py")
    assert {module._OLD: module._NEW} == RENAMED
    assert module._NEW in ROLES and module._OLD not in ROLES


def test_the_migrations_run_in_one_line_ending_with_the_rename() -> None:
    """Dev's last migration (WFRUNNER_0001), then CCD_0002, then ROLE_0004: one head, no branch."""
    assert _migration(CASE_ACTIONS).down_revision == "WFRUNNER_0001"
    assert _migration(VERSIONS / "ROLE_0004_rename_sales_role.py").down_revision == "CCD_0002"
