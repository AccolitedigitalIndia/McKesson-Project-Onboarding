"""Give the cases of a staff member who lost access back to the Team Lead (AC8).

An open case whose owner is disabled, or no longer staff of the case's tenant (no role, or not
a member), loses its owner. A case with no owner is the Onboarding Team Lead's, who names a new
one (the assign task). The rule for who may own a case is the repository's
(``IntakeRepository.release_unqualified_owners``), the one ``assign_owner`` enforces.
The inbox bridge (``temporal/bridge.py``) calls this on each pass: when an event arrives
and every ``SCAN_FALLBACK_SECONDS``, so every way access can be removed (user-service, Okta,
the role and tenant admin) is covered without any service calling this one, and a pass with
nothing to do changes nothing. Ids and counts only are logged (ADR-0005).
"""

from __future__ import annotations

import time

from mckesson_logging import get_logger

from app.repository.intake import IntakeRepository
from app.runtime.inbox import Sessions

log = get_logger(__name__)


async def release_cases_of_lost_owners(sessions: Sessions) -> int:
    """Release every open case whose owner no longer qualifies, in one transaction. Returns how
    many cases were released."""
    began = time.monotonic()
    async with sessions() as session:
        released = await IntakeRepository(session).release_unqualified_owners()
        if not released:
            return 0
        await session.commit()
    for case in released:
        log.info(
            "case_owner_released",
            onboarding_case_uid=str(case.case_uid),
            former_owner_uid=str(case.former_owner_uid),
            tenant_uid=str(case.tenant_uid),
        )
    log.info(
        "case_owners_released",
        count=len(released),
        duration_ms=round((time.monotonic() - began) * 1000, 2),
    )
    return len(released)
