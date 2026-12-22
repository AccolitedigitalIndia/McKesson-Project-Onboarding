"""The workflow runner.

Runs the workflow controller for each onboarding and sends the actions it decides on.

Runtime sys.path bootstrap for `mckesson_logging` (packages/python/mckesson-onboard-logging,
ADR-0005). It is not an
installed dependency (that project uses `package-mode = false`), so uvicorn at `pnpm dev` would not
find it. Pytest gets it from `pythonpath` in pyproject.toml. In the Docker image the sources are
copied under /srv/packages and surfaced through PYTHONPATH, so this walk finds nothing and
does nothing.
"""

from __future__ import annotations

import sys
from pathlib import Path

__version__ = "0.1.0"


def _in_workflow_sandbox() -> bool:
    """Temporal re-imports a workflow's modules in a sandbox that forbids ``Path.resolve``. The
    path was already set up by the host's own import of this package, and workflow code does not
    log, so the walk below is skipped there."""
    try:
        from temporalio.workflow import unsafe
    except ImportError:
        return False
    return bool(unsafe.in_sandbox())


if not _in_workflow_sandbox():
    _here = Path(__file__).resolve()
    # packages that are put on the path, not installed: the logging module, and the models shared
    # with case-service (the onboarding settings)
    _pending = {
        Path("packages") / "python" / "mckesson-onboard-logging" / "src",
        Path("packages") / "python" / "mckesson-onboard-shared-api" / "src",
    }
    for _parent in _here.parents[: min(6, len(_here.parents))]:
        for _rel in sorted(_pending):
            _candidate = _parent / _rel
            if _candidate.is_dir():
                if str(_candidate) not in sys.path:
                    sys.path.insert(0, str(_candidate))
                _pending.discard(_rel)
        if not _pending:
            break
