"""The settings the jobs read from the environment."""

from __future__ import annotations

from collections.abc import Mapping

INACTIVE_USER_DAYS = "INACTIVE_USER_DAYS"
INACTIVE_REPORT_KEEP_DAYS = "INACTIVE_REPORT_KEEP_DAYS"
DEFAULT_REPORT_KEEP_DAYS = 30


class JobConfigError(Exception):
    """A setting a job needs is missing or not valid. The run is recorded as failed."""


def _whole_days(env: Mapping[str, str], name: str) -> int | None:
    """The setting as a whole number of days of at least 1, or None when it is not set."""
    raw = env.get(name, "").strip()
    if not raw:
        return None
    try:
        days = int(raw)
    except ValueError:
        raise JobConfigError(f"{name} must be a whole number") from None
    if days < 1:
        raise JobConfigError(f"{name} must be at least 1")
    return days


def inactive_days(env: Mapping[str, str]) -> int:
    """Days without a sign-in after which a user is inactive (``INACTIVE_USER_DAYS``, at least 1).

    There is no default in code: the number is a setting, changed in the deployment's values.
    """
    days = _whole_days(env, INACTIVE_USER_DAYS)
    if days is None:
        raise JobConfigError(f"{INACTIVE_USER_DAYS} is not set")
    return days


def report_keep_days(env: Mapping[str, str]) -> int:
    """How many days the report rows of earlier runs are kept (``INACTIVE_REPORT_KEEP_DAYS``).

    Each run writes its own copy of the report; rows of runs older than this are deleted at the
    start of the next run, so the table does not grow without limit. The ``job_run`` rows stay.
    """
    days = _whole_days(env, INACTIVE_REPORT_KEEP_DAYS)
    return DEFAULT_REPORT_KEEP_DAYS if days is None else days
