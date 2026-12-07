"""Internal API application package.

Runtime sys.path bootstrap for the sibling packages this service imports. They are not installed
dependencies (the poetry projects use `package-mode = false`), so uvicorn at `pnpm dev` and direct
`python` entry points would not find them. Pytest gets them from `pythonpath` in pyproject.toml.

- `auth_core`: the shared Okta session login (packages/python/auth-core)
- `session_core`, `authz_core`, `session_login`: sessions in the database, the shared route
  interceptor and the sign-in backend that joins them to auth-core (MPL-351, ADR-0006)
- `mckesson_db`: the shared SQLAlchemy models and engine helpers (packages/python/db-migrations)
- `onboard_logging`: shared logging, correlation and telemetry (packages/python/logging, ADR-0005)
- `shared_api`: the shared API contract of the Command Center queue (packages/python/schemas)

In the Docker image the sources are copied to /app/shared-py-src, /app/db-src,
/app/shared-logging-src and /app/schemas-src and surfaced through PYTHONPATH (see
apps/bff-internal/Dockerfile), so this walk finds nothing and does nothing.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Bounded walk up from app/ (a copied-in path such as /app/src/app/__init__.py is shallow, so
# the search ends quickly and no-ops).
_here = Path(__file__).resolve()
for _package in (
    "auth-core",
    "session-core",
    "authz-core",
    "session-login",
    "db-migrations",
    "logging",
    "schemas",
):
    for _parent in _here.parents[: min(6, len(_here.parents))]:
        _candidate = _parent / "packages" / "python" / _package / "src"
        if _candidate.is_dir():
            if str(_candidate) not in sys.path:
                sys.path.insert(0, str(_candidate))
            break
