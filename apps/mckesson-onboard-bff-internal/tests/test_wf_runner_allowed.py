"""The proxy keeps its own list of first path segments (`_ALLOWED`); the shared console paths
live in `@mckesson/api-types`. A console route added to one and not the other would answer 404,
so this test reads `WF_CONSOLE_PATHS` as text and checks every worker route passes the filter."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from app.routes.wf_runner import _ALLOWED, _case_route_exists

API_TS = Path(__file__).resolve().parents[3] / "packages" / "js" / "api-types" / "src" / "api.ts"
ENTRY = re.compile(r"^\s*(\w+):\s*`\$\{WF_CONSOLE_BASE\}/([^`]*)`", re.MULTILINE)


def _console_paths() -> dict[str, str]:
    text = API_TS.read_text(encoding="utf-8")
    block = text.split("export const WF_CONSOLE_PATHS", 1)[1].split("} as const", 1)[0]
    return {name: path for name, path in ENTRY.findall(block)}


def test_every_worker_console_path_passes_the_proxy_filter() -> None:
    paths = _console_paths()
    assert len(paths) > 20, "the WF_CONSOLE_PATHS block was not parsed"
    missing = {
        name: path
        for name, path in paths.items()
        if not name.startswith("cfg") and path.split("/")[0] not in _ALLOWED
    }
    assert not missing, f"console paths the proxy would answer with 404: {missing}"


def test_configurator_paths_go_through_the_configurator_prefix() -> None:
    cfg = {n: p for n, p in _console_paths().items() if n.startswith("cfg")}
    assert cfg
    assert all(p.startswith("configurator/") for p in cfg.values())
    assert "configurator" in _ALLOWED


@pytest.mark.parametrize(
    ("method", "path", "exists"),
    [
        ("GET", "cases", True),
        ("GET", "cases/abc", True),
        ("POST", "cases/abc/trash", True),
        ("POST", "cases/abc/restore", True),
        ("POST", "cases/abc/move-time", True),
        ("POST", "cases", False),  # nothing creates a case here
        ("POST", "cases/abc", False),
        ("POST", "cases/anything", False),
        ("POST", "cases/abc/anything", False),
        ("GET", "cases/abc/trash", False),
        ("GET", "cases/abc/rules", True),
        ("POST", "cases/abc/rules/simulate", True),
        ("POST", "cases/abc/rules", False),
        ("GET", "cases/abc/rules/simulate", False),
        ("POST", "cases/abc/rules/anything", False),
        ("POST", "cases/abc/rules/simulate/extra", False),
        ("POST", "cases/abc/trash/extra", False),
    ],
)
def test_below_cases_only_the_real_routes_pass(method: str, path: str, exists: bool) -> None:
    assert _case_route_exists(method, path.split("/")) is exists
