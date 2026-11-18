"""Internal API application package.

Runtime sys.path bootstrap for `auth_core`: it is a sibling package, not an
installed dependency (poetry `package-mode = false`). Pytest gets it from the
`pythonpath` setting in pyproject.toml; uvicorn at `pnpm dev` needs this walk.
In Docker the package is copied to /app/shared-py-src and surfaced via
PYTHONPATH, so the walk no-ops there.
"""

from __future__ import annotations

import sys
from pathlib import Path

_here = Path(__file__).resolve()
for _parent in _here.parents[: min(6, len(_here.parents))]:
    _candidate = _parent / "packages" / "python" / "auth-core" / "src"
    if _candidate.is_dir():
        if str(_candidate) not in sys.path:
            sys.path.insert(0, str(_candidate))
        break
