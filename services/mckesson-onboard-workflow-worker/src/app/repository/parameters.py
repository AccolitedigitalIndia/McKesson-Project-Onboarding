"""Named settings of a workflow, from ``config.config_parameter``.

A parameter belongs to a scope (foundation, provider, scs). An onboarding runs a workflow, a
workflow has a scope, so the parameter of the onboarding's own scope wins and the foundation one is
the fallback. They are read when they are needed, not at start-up, so a change applies at once.
"""

from __future__ import annotations

import uuid

from mckesson_logging import get_logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)


async def whole_number(session: AsyncSession, key: str, case_uid: uuid.UUID, default: int) -> int:
    """A parameter that is a whole number of at least 1, for this onboarding.

    ``default`` is used if there is no such parameter or its value is not usable (a warning names
    the key, never the value): a bad setting must not stop the controller.
    """
    found = (
        await session.execute(
            text(
                "SELECT p.value_text FROM runtime.onboarding_case c "
                "JOIN config.workflow_version v ON v.uid = c.workflow_version_uid "
                "JOIN config.workflow w ON w.uid = v.workflow_uid "
                "JOIN config.config_parameter p ON p.param_key = :k "
                "AND p.config_scope IN (w.config_scope, 'foundation') "
                "WHERE c.uid = :c ORDER BY (p.config_scope = 'foundation') LIMIT 1"
            ),
            {"k": key, "c": case_uid},
        )
    ).scalar_one_or_none()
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
