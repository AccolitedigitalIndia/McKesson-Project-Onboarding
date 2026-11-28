"""The first evaluation: it derives the step states and marks the events it was given processed.

Uses the fixtures of ``test_event_api``: a published workflow, each test in a rolled-back
savepoint.
"""

from __future__ import annotations

import httpx
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from app.runtime.claim import pending_events
from app.runtime.evaluation import evaluate_onboarding
from tests.integration.test_event_api import (  # noqa: F401  (fixtures)
    client,
    db,
    event,
    one,
    post,
    published,
    started,
)


async def evaluate(db: AsyncConnection, case: str) -> int:  # noqa: F811
    import uuid

    async with AsyncSession(bind=db, join_transaction_mode="create_savepoint") as session:
        events = await pending_events(session, uuid.UUID(case))
        await evaluate_onboarding(session, uuid.UUID(case), events)
        await session.commit()
    return len(events)


async def test_the_evaluation_marks_the_events_it_was_given_processed(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await started(client, "006-eval-1")
    assert (
        await post(client, event("portal.customer.signed_in", {"onboarding_id": case}))
    ).status_code == 202
    assert await evaluate(db, case) == 2
    assert (
        await one(
            db,
            f"SELECT count(*) FROM runtime.event_inbox WHERE onboarding_case_uid = '{case}' "
            "AND status = 'processed' AND processed_at IS NOT NULL",
        )
        == 2
    )
    assert (
        await one(
            db,
            f"SELECT count(*) FROM runtime.event_inbox WHERE onboarding_case_uid = '{case}' "
            "AND status = 'new'",
        )
        == 0
    )


async def test_with_no_events_it_changes_nothing(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await started(client, "006-eval-2")
    await evaluate(db, case)
    assert await evaluate(db, case) == 0, "the first evaluation took the start event"
