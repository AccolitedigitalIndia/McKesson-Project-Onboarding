"""Start-up checks that stop the app from booting into an unsafe configuration."""

from __future__ import annotations

import os

from app.auth import is_development_env
from app.logging import get_logger

log = get_logger(__name__)

# What the Okta lifecycle hook (MPL344-D1) needs to follow an account and to reset a reactivated
# person's factors. Without them an event is acknowledged to Okta but not recorded.
OKTA_LIFECYCLE_ENV = ("INVITATION_SERVICE_URL", "INVITATION_SERVICE_API_KEY", "USER_SERVICE_TOKEN")


def assert_customer_isolation_configured() -> None:
    """Refuse to start where customer isolation could not work (MPL-351 AC4).

    The per-customer checks in ``app.access`` need the database. Outside ``ENVIRONMENT=local``
    (an unset ENVIRONMENT counts as production) the app therefore needs ``DATABASE_URL``.
    """
    if is_development_env():
        return
    if not os.getenv("DATABASE_URL", "").strip():
        raise RuntimeError(
            "DATABASE_URL must be set outside ENVIRONMENT=local: without a "
            "database the customer isolation checks cannot run."
        )


def check_okta_lifecycle_configured() -> list[str]:
    """Log an ERROR naming the variables the Okta lifecycle hook is missing; return them.

    Outside ENVIRONMENT=local only. It does not stop the app: the rest of it works without
    them. But the hook would answer 200 to every lifecycle event while recording nothing
    (the status is not synced, a reactivated person keeps their old passkey), and Okta would
    never redeliver. The ERROR at start-up is what makes that visible.
    """
    if is_development_env():
        return []
    missing = [name for name in OKTA_LIFECYCLE_ENV if not os.getenv(name, "").strip()]
    if missing:
        log.error("okta_lifecycle_config_missing", missing=missing)
    return missing
