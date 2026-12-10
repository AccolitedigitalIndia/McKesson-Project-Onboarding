"""API application package.

Runtime sys.path bootstrap for `shared_api` — `mckesson-onboard-shared-api` is a
sibling package, not an installed dependency (both poetry projects use
`package-mode = false`). Pytest picks it up via the pythonpath config
in pyproject.toml, but uvicorn at `pnpm dev` and direct `poetry run
python` entry points do not — without this, `from shared_api.schemas
import ...` in e.g. `app.data.fixtures` fails at import.

The bootstrap runs at package import time so every entry point
(uvicorn, pytest, ad-hoc scripts under apps/mckesson-onboard-bff-customer) gets the same
import resolution. In the Docker image schemas is copied to
/app/shared-py-src and surfaced via PYTHONPATH (see
apps/mckesson-onboard-bff-customer/Dockerfile), so this walk no-ops there.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Walk up from app/ looking for a repo root that contains the expected
# schemas tree. Bounded walk (up to 6 levels) so a shallow layout — e.g.
# a copied-in container path like /app/src/app/__init__.py — fails the
# search cheaply and no-ops rather than raising IndexError on parents[N].
_here = Path(__file__).resolve()
# `mckesson-onboard-shared-api`, `auth-core`, `session-core` (ADR-0006), `authz-core` (MPL-351),
# `session-login`, `mckesson_db` (db), `mckesson-onboard-logging` (ADR-0005) and `okta-client`
# (the lost-passkey replacement) and `thirdparty-client` (NPI Registry executor) are sibling packages: each is found by walking up to the repo
# root and put on sys.path.
for _package in (
    "mckesson-onboard-shared-api",
    "mckesson-onboard-auth-core",
    "mckesson-onboard-session-core",
    "mckesson-onboard-authz-core",
    "mckesson-onboard-session-login",
    "mckesson-onboard-db",
    "mckesson-onboard-logging",
    "mckesson-onboard-okta-client",
    "mckesson-onboard-thirdparty-client",
):
    for _parent in _here.parents[: min(6, len(_here.parents))]:
        _candidate = _parent / "packages" / "python" / _package / "src"
        if _candidate.is_dir():
            if str(_candidate) not in sys.path:
                sys.path.insert(0, str(_candidate))
            break
