"""Give the cases of a staff member who lost access back to the Team Lead (AC8).

An open case whose owner is disabled, or no longer staff of the case's tenant or of the McKesson
tenant (no role, or not a member), loses its owner. A McKesson-tenant owner is kept: a McKesson
Team Lead may assign from that pool (``owner_pool_tenants``). A case with no owner is the
Onboarding Team Lead's, who names a new one (the assign task). The rule for who may own a
case is the repository's (``IntakeRepository.release_unqualified_owners``), the one
``assign_owner`` enforces.
The inbox bridge (``temporal/bridge.py``) calls this on each pass: when an event arrives
and every ``SCAN_FALLBACK_SECONDS``, so every way access can be removed (user-service, Okta,
the role and tenant admin) is covered without any service calling this one, and a pass with
nothing to do changes nothing. Ids and counts only are logged (ADR-0005).
"""

from __future__ import annotations

import time

from mckesson_logging import get_logger

from app.identity import current as current_identity
from app.repository.intake import IntakeRepository, unqualified_pairs
from app.runtime.inbox import Sessions

log = get_logger(__name__)


async def release_cases_of_lost_owners(sessions: Sessions) -> int:
    """Release every open case whose owner no longer qualifies. Returns how many cases were
    released. Three steps, so that no database session is open while the user-service answers:
    read the (owner, tenant) pairs, ask the user-service about each, then release the failing
    pairs in one short transaction."""
    began = time.monotonic()
    async with sessions() as session:
        pairs = await IntakeRepository(session).owner_case_pairs()
    if not pairs:
        return 0
    lost = await unqualified_pairs(current_identity(), pairs)
    if not lost:
        return 0
    async with sessions() as session:
        released = await IntakeRepository(session).release_owners(lost)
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
