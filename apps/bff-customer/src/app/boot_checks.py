"""Start-up checks that stop the app from booting into an unsafe configuration."""

from __future__ import annotations

import os

from app.auth import is_development_env


def assert_customer_isolation_configured() -> None:
    """Refuse to start where customer isolation could not work (MPL-351 AC4).

    The per-customer checks in ``app.access`` need the database, and ``DEMO_MODE`` switches the
    ownership checks off. Outside ``ENVIRONMENT=local|development|dev`` (an unset ENVIRONMENT
    counts as production) the app therefore needs ``DATABASE_URL`` and must not run ``DEMO_MODE``.
    Inside those environments the check passes silently.
    """
    if is_development_env():
        return
    if not os.getenv("DATABASE_URL", "").strip():
        raise RuntimeError(
            "DATABASE_URL must be set outside ENVIRONMENT=local|development|dev: without a "
            "database the customer isolation checks cannot run."
        )
    if os.getenv("DEMO_MODE", "false").strip().lower() == "true":
        raise RuntimeError(
            "DEMO_MODE must not be enabled outside ENVIRONMENT=local|development|dev: it turns "
            "the customer ownership checks off."
        )
