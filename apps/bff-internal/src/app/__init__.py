"""Internal API application package.

Runtime sys.path bootstrap for the sibling packages `auth_core` (shared Okta session login)
and `mckesson_db` (shared SQLAlchemy models and engine helpers). They are not installed
dependencies (poetry `package-mode = false`). Pytest gets them from `pythonpath` in
pyproject.toml; uvicorn at `pnpm dev` needs this walk.

In the Docker image they are copied to /app/shared-py-src and /app/db-src and surfaced via
PYTHONPATH (see apps/bff-internal/Dockerfile), so the walk finds nothing and does nothing.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Bounded walk up from app/ (a copied-in path such as /app/src/app/__init__.py is shallow, so
# the search ends quickly and no-ops).
_here = Path(__file__).resolve()
_PACKAGES = ("auth-core", "db-migrations")
for _parent in _here.parents[: min(6, len(_here.parents))]:
    _roots = [_parent / "packages" / "python" / _p / "src" for _p in _PACKAGES]
    _found = [str(_r) for _r in _roots if _r.is_dir()]
    if _found:
        for _c in reversed(_found):
            if _c not in sys.path:
                sys.path.insert(0, _c)
        break
