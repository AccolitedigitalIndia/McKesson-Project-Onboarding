"""Migration VIS_0001 and the matrix module say the same thing, and the new code is not one that
other roles already hold (no migration, database or role is touched here)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

from mckesson_db.departments import FULL_VIEW_ROLES
from mckesson_db.permission_matrix import (
    ACTIONS,
    ROLES,
    VIEW_ALL_IN_TENANT,
    VISIBILITY_ACTIONS,
    VISIBILITY_ROLES,
)

PATH = (
    Path(__file__).resolve().parents[1]
    / "migrations"
    / "versions"
    / "VIS_0001_view_all_in_tenant_permission.py"
)


def _migration():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("migration_vis_0001", PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_migration_holds_the_same_code_and_roles_as_the_matrix_module() -> None:
    module = _migration()
    assert {module._CODE: module._DESCRIPTION} == VISIBILITY_ACTIONS
    assert set(module._ROLES) == set(VISIBILITY_ROLES)
    assert all(codes == {module._CODE} for codes in VISIBILITY_ROLES.values())


def test_the_code_goes_to_the_roles_that_saw_every_case_before() -> None:
    """The release changes nothing for anyone: the roles of the old role-name list hold the code."""
    assert set(VISIBILITY_ROLES) == FULL_VIEW_ROLES


def test_the_code_is_not_part_of_the_documents_grid() -> None:
    """The grid tests compare ACTIONS and ROLES exactly; the visibility code stays outside them,
    like the codes of PERM_0001."""
    assert VIEW_ALL_IN_TENANT not in ACTIONS
    assert all(VIEW_ALL_IN_TENANT not in codes for codes in ROLES.values())


def test_the_migration_follows_sales_0001() -> None:
    assert _migration().down_revision == "SALES_0001"
