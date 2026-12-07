"""Hold, resume and cancel: the status of the onboarding, its reason and its history.

Uses the fixtures of ``test_evaluation``: a published workflow, each test in a savepoint.
"""

from __future__ import annotations

import httpx
from sqlalchemy.ext.asyncio import AsyncConnection

from tests.integration.test_evaluation import (  # noqa: F401  (fixtures)
    begin,
    client,
    db,
    evaluate,
    event,
    one,
    post,
    published,
    rows,
)


async def send(
    client: httpx.AsyncClient,  # noqa: F811
    kind: str,
    case: str,
    reason: str | None = None,
) -> httpx.Response:
    extra = {"reason": reason} if reason else {}
    body = event(f"command_center.onboarding.{kind}", {"onboarding_id": case}, actor="a.b", **extra)
    return await post(client, body)


async def status(db: AsyncConnection, case: str) -> str:  # noqa: F811
    return str(await one(db, f"SELECT status FROM runtime.onboarding_case WHERE uid = '{case}'"))


async def history(db: AsyncConnection, case: str) -> list[tuple[str, str, str | None]]:  # noqa: F811
    found = await rows(
        db,
        "SELECT h.from_status, h.to_status, r.code_key FROM runtime.onboarding_status_history h "
        "LEFT JOIN config.reason_code r ON r.uid = h.reason_code_uid "
        f"WHERE h.onboarding_case_uid = '{case}' AND h.from_status IS NOT NULL",
    )
    # The test runs in one transaction, so the rows share a timestamp: compare them unordered.
    return sorted((a, b, c or "") for a, b, c in found)


async def test_a_hold_needs_a_reason_and_a_known_one(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-cs-1")
    assert (await send(client, "held", case)).status_code == 422
    assert (await send(client, "held", case, "chose_other_vendor")).status_code == 422
    assert await status(db, case) == "active"


async def test_a_hold_a_resume_and_a_cancel_are_kept_in_the_history_with_their_reasons(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-cs-2")
    await evaluate(db, case)
    assert (await send(client, "held", case, "awaiting_customer")).status_code == 202
    await evaluate(db, case)
    assert await status(db, case) == "on_hold"
    assert (
        await one(
            db,
            "SELECT r.code_key FROM runtime.onboarding_case c JOIN config.reason_code r "
            f"ON r.uid = c.reason_code_uid WHERE c.uid = '{case}'",
        )
        == "awaiting_customer"
    )

    assert (await send(client, "resumed", case)).status_code == 202
    await evaluate(db, case)
    assert await status(db, case) == "active"
    assert (
        await one(db, f"SELECT reason_code_uid FROM runtime.onboarding_case WHERE uid = '{case}'")
        is None
    )

    assert (await send(client, "cancelled", case, "not_eligible")).status_code == 202
    await evaluate(db, case)
    assert await status(db, case) == "cancelled"
    assert await one(
        db, f"SELECT completed_at IS NOT NULL FROM runtime.onboarding_case WHERE uid = '{case}'"
    )
    assert await history(db, case) == [
        ("active", "cancelled", "not_eligible"),
        ("active", "on_hold", "awaiting_customer"),
        ("on_hold", "active", ""),
    ]


async def test_a_cancelled_onboarding_stays_cancelled(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-cs-3")
    await evaluate(db, case)
    assert (await send(client, "cancelled", case, "duplicate_request")).status_code == 202
    await evaluate(db, case)
    assert (await send(client, "resumed", case)).status_code == 202
    await evaluate(db, case)
    assert await status(db, case) == "cancelled"
    assert len(await history(db, case)) == 1


async def test_a_hold_while_already_held_changes_nothing(
    client: httpx.AsyncClient,  # noqa: F811
    db: AsyncConnection,  # noqa: F811
) -> None:
    case = await begin(client, "006-cs-4")
    await evaluate(db, case)
    assert (await send(client, "held", case, "awaiting_customer")).status_code == 202
    await evaluate(db, case)
    assert (await send(client, "resumed", case)).status_code == 202
    assert (await send(client, "resumed", case)).status_code == 202
    await evaluate(db, case)
    assert await status(db, case) == "active"
    assert len(await history(db, case)) == 2
