"""User service package.

Runtime sys.path bootstrap for `mckesson_logging` (packages/python/mckesson-onboard-logging,
ADR-0005): the shared
logging package is not an installed dependency, and `session_core` (installed as a path
dependency) imports it. Pytest gets it from `pythonpath` in pyproject.toml; in the Docker image it
is surfaced through PYTHONPATH, so this walk finds nothing and does nothing there.
"""

from __future__ import annotations

import sys
from pathlib import Path

_here = Path(__file__).resolve()
for _parent in _here.parents[: min(6, len(_here.parents))]:
    _candidate = _parent / "packages" / "python" / "mckesson-onboard-logging" / "src"
    if _candidate.is_dir():
        if str(_candidate) not in sys.path:
            sys.path.insert(0, str(_candidate))
        break
