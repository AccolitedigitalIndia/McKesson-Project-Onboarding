"""Wake a case's workflow after a route has committed its change.

A route that changes what the workflow waits for (a hold, resume or cancel, a task answer) commits
first, then calls ``wake_after_commit``: the workflow looks at the database again now, not at its
next timer. A failed wake is reported, never raised: the change is committed and the bridge's next
pass wakes the case.
"""

from __future__ import annotations

import uuid
from typing import Any

from mckesson_logging import get_logger

from app.temporal.client import load_labels, wake_case

log = get_logger(__name__)


async def wake_after_commit(app_state: Any, case_uid: uuid.UUID) -> bool:
    """True when the case was woken; False with no Temporal client (local mode) or a failed wake."""
    client = getattr(app_state, "temporal_client", None)
    if client is None:
        return False
    try:
        labels = await load_labels(app_state.session_factory, str(case_uid))
        await wake_case(client, app_state.temporal_settings, str(case_uid), labels)
    except Exception as exc:
        log.warning("workflow_wake_failed", case_uid=str(case_uid), error_type=type(exc).__name__)
        return False
    return True
