"""Named settings of a workflow, from the configurator-service (``config_parameter``).

A parameter belongs to a scope (foundation, provider, scs). An onboarding runs a workflow, a
workflow has a scope, so the parameter of the onboarding's own scope wins and the foundation one is
the fallback. They are read when they are needed, not at start-up, so a change applies at once.
"""

from __future__ import annotations

import uuid

from mckesson_logging import get_logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config_client import ConfigUnavailable
from app.config_client import current as current_catalog

log = get_logger(__name__)


async def foundation_number(key: str, default: float) -> float:
    """A foundation-scope setting that is a number above 0, for the checks that belong to no case.

    ``default`` is used when there is no such parameter, its value is not usable or the
    configurator-service cannot answer (a warning names the key, never the value): a check that
    runs on a timer must not stop because a setting is missing."""
    found = await _foundation(key)
    if found is None:
        return default
    try:
        value = float(found)
    except ValueError:
        value = 0.0
    if value <= 0:
        log.warning("config_parameter_invalid", param_key=key, used_default=default)
        return default
    return value


async def foundation_choice(key: str, allowed: tuple[str, ...], default: str) -> str:
    """A foundation-scope setting that is one of ``allowed``; otherwise ``default`` (a warning)."""
    found = await _foundation(key)
    if found is None:
        return default
    value = found.strip()
    if value not in allowed:
        log.warning("config_parameter_invalid", param_key=key, used_default=default)
        return default
    return value


async def foundation_text(key: str, default: str) -> str:
    """A foundation-scope setting that is a non-empty text; otherwise ``default``."""
    found = await _foundation(key)
    return found.strip() if found and found.strip() else default


async def _foundation(key: str) -> str | None:
    try:
        return await current_catalog().parameter(key, None)
    except ConfigUnavailable:
        log.warning("config_parameter_unavailable", param_key=key)
        return None


async def whole_number(
    session: AsyncSession,
    key: str,
    case_uid: uuid.UUID,
    default: int,
    *,
    default_when_unavailable: bool = False,
) -> int:
    """A parameter that is a whole number of at least 1, for this onboarding.

    ``default`` is used if there is no such parameter or its value is not usable (a warning names
    the key, never the value): a bad setting must not stop the controller. With
    ``default_when_unavailable`` it is also used when the configurator-service cannot answer (a
    warning is logged): for the code that RECORDS a failure, which must not itself fail because
    the service that made the work fail is down. Everywhere else the outage is raised.
    """
    version = (
        await session.execute(
            text("SELECT workflow_version_uid FROM runtime.onboarding_case WHERE uid = :c"),
            {"c": case_uid},
        )
    ).scalar_one_or_none()
    # the configurator-service applies the scope rule: the version's own scope, else foundation
    try:
        found = await current_catalog().parameter(key, version)
    except ConfigUnavailable:
        if not default_when_unavailable:
            raise
        log.warning("config_parameter_unavailable", param_key=key, used_default=default)
        return default
    if found is None:
        return default
    try:
        value = int(found)
    except ValueError:
        value = 0
    if value < 1:
        log.warning("config_parameter_invalid", param_key=key, used_default=default)
        return default
    return value
