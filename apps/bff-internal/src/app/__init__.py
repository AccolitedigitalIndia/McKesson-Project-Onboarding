"""Internal API application package.

Runtime sys.path bootstrap for `mckesson_db` (the shared SQLAlchemy models and engine helpers in
packages/python/db-migrations). It is a sibling package, not an installed dependency, so
uvicorn at `pnpm dev` and direct `python` entry points would not find it. Pytest also gets it
from `pythonpath` in pyproject.toml.

In the Docker image the package source is copied to /app/db-src and surfaced through
PYTHONPATH (see apps/bff-internal/Dockerfile), so this walk finds nothing and does nothing.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Bounded walk up from app/ (a copied-in path such as /app/src/app/__init__.py is shallow, so
# the search ends quickly and no-ops).
_here = Path(__file__).resolve()
for _parent in _here.parents[: min(6, len(_here.parents))]:
    _candidate = _parent / "packages" / "python" / "db-migrations" / "src"
    if _candidate.is_dir():
        if str(_candidate) not in sys.path:
            sys.path.insert(0, str(_candidate))
        break
