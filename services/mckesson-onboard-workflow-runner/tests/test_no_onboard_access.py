"""The runner reads and writes no ``onboard.*`` table: the user-service owns them (ADR-0008).

Everything the runner knows of people and tenants comes from the user-service's API
(``app.identity``). This fails if any SQL string in the runner names an ``onboard`` table (a read
too), or if the runner imports a loader or a model that reads one.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "app"
# ``FROM onboard.x``, ``JOIN onboard."user"``, ``INSERT INTO onboard.x``, ``UPDATE onboard.x``...
SQL = re.compile(
    r"\b(FROM|JOIN|INTO|UPDATE|DELETE\s+FROM|TABLE|USING)\s+onboard\s*\.", re.IGNORECASE
)
# What reads an onboard table behind the caller's back.
LOADERS = {"load_permission_codes", "load_staff_access", "load_staff_tenants"}
MODELS = {
    "Tenant",
    "User",
    "UserTenant",
    "UserGroup",
    "UserAddonInfo",
    "AuthGroup",
    "AuthPermission",
    "AuthGroupPermission",
}


def _trees() -> list[tuple[Path, ast.Module]]:
    return [
        (path, ast.parse(path.read_text(encoding="utf-8"), filename=str(path)))
        for path in SRC.rglob("*.py")
    ]


def test_no_sql_of_the_runner_names_an_onboard_table() -> None:
    offenders = [
        f"{path.relative_to(SRC)}:{node.lineno}"
        for path, tree in _trees()
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and SQL.search(node.value)
    ]
    assert offenders == []


def test_the_runner_imports_no_loader_or_model_that_reads_an_onboard_table() -> None:
    offenders = []
    for path, tree in _trees():
        for node in ast.walk(tree):
            if not isinstance(node, ast.ImportFrom) or not (node.module or "").startswith(
                "mckesson_db"
            ):
                continue
            names = {alias.name for alias in node.names}
            if names & LOADERS or (
                (node.module or "").startswith("mckesson_db.models") and names & MODELS
            ):
                offenders.append(f"{path.relative_to(SRC)}:{node.lineno}")
    assert offenders == []
