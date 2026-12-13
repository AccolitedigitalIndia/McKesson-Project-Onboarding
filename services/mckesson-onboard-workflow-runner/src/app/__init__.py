"""The workflow runner.

Runs the workflow controller for each onboarding and sends the actions it decides on.

Runtime sys.path bootstrap for `mckesson_logging` (packages/python/mckesson-onboard-logging,
ADR-0005). It is not an
installed dependency (that project uses `package-mode = false`), so uvicorn at `pnpm dev` would not
find it. Pytest gets it from `pythonpath` in pyproject.toml. In the Docker image the sources are
copied to /srv/shared-logging-src and surfaced through PYTHONPATH, so this walk finds nothing and
does nothing.
"""

from __future__ import annotations

import sys
from pathlib import Path

__version__ = "0.1.0"

_here = Path(__file__).resolve()
for _parent in _here.parents[: min(6, len(_here.parents))]:
    _candidate = _parent / "packages" / "python" / "mckesson-onboard-logging" / "src"
    if _candidate.is_dir():
        if str(_candidate) not in sys.path:
            sys.path.insert(0, str(_candidate))
        break
