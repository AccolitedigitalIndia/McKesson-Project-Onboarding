"""The proxy keeps its own list of first path segments (`_ALLOWED`); the shared console paths
live in `@mckesson/api-types`. A console route added to one and not the other would answer 404,
so this test reads `WF_CONSOLE_PATHS` as text and checks every worker route passes the filter."""

from __future__ import annotations

import re
from pathlib import Path

from app.routes.wf_runner import _ALLOWED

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
