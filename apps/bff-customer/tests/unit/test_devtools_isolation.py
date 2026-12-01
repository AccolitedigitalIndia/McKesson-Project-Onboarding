"""The mock and demo code lives in `app.devtools` and nothing in production imports it eagerly.

`main.py` imports `app.devtools` only inside a development-environment branch, and the two other
callers (`signin`, `access`) import it inside a function that only runs for the mock gateway. A
module-level import anywhere else would load the mock token route and the fake identity provider
into a production process, so this test fails on one.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from app.main import create_app

SRC = Path(__file__).resolve().parents[2] / "src" / "app"


def _module_level_devtools_imports(path: Path) -> list[int]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    lines: list[int] = []
    for node in tree.body:  # top level only: an import inside a function is lazy
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("app.devtools"):
            lines.append(node.lineno)
        elif isinstance(node, ast.Import) and any(
            a.name.startswith("app.devtools") for a in node.names
        ):
            lines.append(node.lineno)
    return lines


def test_no_production_module_imports_devtools_at_module_level() -> None:
    offenders = {
        str(path.relative_to(SRC)): lines
        for path in SRC.rglob("*.py")
        if "devtools" not in path.relative_to(SRC).parts
        and (lines := _module_level_devtools_imports(path))
    }
    assert offenders == {}


def test_devtools_routes_are_mounted_in_a_development_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ENVIRONMENT", "local")
    paths = {getattr(r, "path", "") for r in create_app().routes}
    assert "/auth/mock-token" in paths


def test_the_production_auth_module_has_no_mock_token_route() -> None:
    from app.routes.auth import router

    assert "/auth/mock-token" not in {getattr(r, "path", "") for r in router.routes}
