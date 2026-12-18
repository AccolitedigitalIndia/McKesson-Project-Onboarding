"""The settings the jobs read from the environment. Nothing here has a default in code."""

from __future__ import annotations

from collections.abc import Mapping

INACTIVE_USER_DAYS = "INACTIVE_USER_DAYS"


class JobConfigError(Exception):
    """A setting a job needs is missing or not valid. The run is recorded as failed."""


def inactive_days(env: Mapping[str, str]) -> int:
    """Days without a sign-in after which a user is inactive (``INACTIVE_USER_DAYS``, at least 1).

    There is no default in code: the number is a setting, changed in the deployment's values.
    """
    raw = env.get(INACTIVE_USER_DAYS, "").strip()
    if not raw:
        raise JobConfigError(f"{INACTIVE_USER_DAYS} is not set")
    try:
        days = int(raw)
    except ValueError:
        raise JobConfigError(f"{INACTIVE_USER_DAYS} must be a whole number") from None
    if days < 1:
        raise JobConfigError(f"{INACTIVE_USER_DAYS} must be at least 1")
    return days
