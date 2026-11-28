"""One evaluation of one onboarding: what the consumer runs for each onboarding it claims.

First version. It reads the onboarding's pinned snapshot and its recorded state, works out where
every step stands with ``wf_engine`` (``derive_steps``), logs the result and marks the events it was
given as processed. It **does not write step instances yet, set timers or queue actions**: those
need the controller's Decision and the writer, which are not written. What an event records (a
value, a decision) was already written when the listener accepted it.

It follows the contract of ``runtime/inbox.py``: it works in the session it is given (which holds
the onboarding's lock), it does not commit, and it leaves no event ``new``.

No rule engine yet (``NoRules``), so a step that depends on a rule stays waiting. Nothing here logs
an event or a value: ids and counts only (ADR-0005).
"""

from __future__ import annotations

import time
import uuid
from collections import Counter

from onboard_logging import get_logger
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from wf_engine.rules import NoRules
from wf_engine.snapshot import parse_snapshot
from wf_engine.steps import derive_steps

from app.repository.intake import SYSTEM
from app.repository.view import ViewRepository
from app.runtime.claim import PendingEvent

log = get_logger(__name__)


async def evaluate_onboarding(
    session: AsyncSession, case_uid: uuid.UUID, events: list[PendingEvent]
) -> None:
    started = time.perf_counter()
    repo = ViewRepository(session)
    if await repo.snapshot_hash(case_uid) is None:
        # a version that was never published has no snapshot: a configuration error, so fail (and
        # retry) rather than mark the events processed
        raise LookupError("the onboarding's workflow version has no snapshot")
    snapshot = parse_snapshot(await repo.snapshot_json(case_uid))
    loaded = await repo.state(case_uid)
    evaluation = derive_steps(snapshot, loaded.state, NoRules())
    counts = Counter(s.state.value for s in evaluation.steps)

    if events:
        await session.execute(
            text(
                "UPDATE runtime.event_inbox SET status = 'processed', processed_at = now(), "
                "updated_by = :sys WHERE uid = ANY(:u) AND status = 'new'"
            ),
            {"sys": SYSTEM, "u": [e.inbox_uid for e in events]},
        )
    log.info(
        "onboarding_steps_derived",
        onboarding_case_uid=str(case_uid),
        events=len(events),
        done=counts["done"],
        in_progress=counts["in_progress"],
        waiting=counts["waiting"],
        duration_ms=round((time.perf_counter() - started) * 1000, 2),
    )
