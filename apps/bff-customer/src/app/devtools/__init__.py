"""LOCAL DEV ONLY: everything that stands in for a real system, kept out of the production code.

* ``mock_token``: POST /auth/mock-token, a signed Bearer JWT for any email (stands in for Okta).
* ``mock_gateway``: the test identity provider behind the app's own sign-in screens.
* ``debug``: the demo facilitator's /debug/* controls; ``demo_seed``: the demo's seeded sessions.

``main.py`` calls `install_devtools` only in a development environment, and imports this package
only then, so a production process never loads (or routes to) any of it. Each handler still keeps
its own flag gate (MOCK_AUTH, DEMO_MODE), so being installed is not the same as being on.
"""

from __future__ import annotations

from app.auth import is_demo_mode
from fastapi import FastAPI


def install_devtools(app: FastAPI) -> None:
    """Mount the development routes on `app` (call only when ``is_development_env()``)."""
    from app.devtools.debug import router as debug_router
    from app.devtools.mock_token import router as mock_token_router

    app.include_router(mock_token_router)
    # ADR-0003: /debug/* does not exist in the ASGI app at all when DEMO_MODE is off, on top of the
    # per-handler 404 gate and the boot-time refusal in main._require_safe_prod_config.
    if is_demo_mode():
        app.include_router(debug_router)


def seed_if_enabled() -> None:
    """Pre-populate the demo state at start-up when DEMO_SEED is on (a no-op otherwise)."""
    from app.devtools.demo_seed import seed_if_enabled as _seed

    _seed()


__all__ = ["install_devtools", "seed_if_enabled"]
