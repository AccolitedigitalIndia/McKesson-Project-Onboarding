"""The duplicate rule of an event type, through ``POST /events`` (runtime/dedupe.py).

``onboard.records.validated`` is used: it takes the status ``passed`` and names its onboarding in
the subject. Each test sets the rule on the event type inside its own savepoint, so the database is
left as it was.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from itests.helpers import event, one, post
from itests.test_event_api import started

TYPE = "onboard.records.validated"


async def _set_rule(db: AsyncConnection, rule: dict[str, Any] | None) -> None:
    await db.execute(
        text(
            "UPDATE config.event_definition SET dedupe_rule = CAST(:r AS jsonb) "
            "WHERE event_type = :t"
        ),
        {"r": json.dumps(rule) if rule is not None else None, "t": TYPE},
    )


def _validated(case: str, **extra: Any) -> dict[str, Any]:
    return event(TYPE, {"onboarding_id": case}, status="passed", **extra)


async def _stored(db: AsyncConnection, case: str) -> int:
    return int(
        await one(
            db,
            "SELECT count(*) FROM runtime.event_inbox "
            f"WHERE event_type = '{TYPE}' AND onboarding_case_uid = '{case}'",
        )
    )


async def test_two_events_with_the_same_parts_are_one_whatever_key_the_sender_gave(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    case = await started(client, "006-dd01")
    await _set_rule(db, {"parts": ["event_type", "subject.ident", "status"]})
    first = await post(client, _validated(case))
    again = await post(client, _validated(case))  # a new sender key
    assert (first.status_code, again.status_code) == (202, 200)
    assert again.json()["status"] == "duplicate"
    assert again.json()["inbox_uid"] == first.json()["inbox_uid"]
    assert await _stored(db, case) == 1


async def test_a_different_subject_is_not_a_duplicate(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    one_case = await started(client, "006-dd02")
    other_case = await started(client, "006-dd03")
    await _set_rule(db, {"parts": ["event_type", "subject.ident", "status"]})
    assert (await post(client, _validated(one_case))).status_code == 202
    assert (await post(client, _validated(other_case))).status_code == 202


async def test_a_type_with_no_rule_keeps_the_senders_key(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    case = await started(client, "006-dd04")
    await _set_rule(db, None)
    first = await post(client, _validated(case))
    again = await post(client, _validated(case))  # another sender key: not a duplicate
    assert (first.status_code, again.status_code) == (202, 202)
    assert first.json()["inbox_uid"] != again.json()["inbox_uid"]


async def test_a_part_the_event_lacks_is_refused_and_nothing_is_stored(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    case = await started(client, "006-dd05")
    await _set_rule(db, {"parts": ["event_type", "subject.ident", "occurred_at"]})
    response = await post(client, _validated(case))  # no occurred_at
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "dedupe_field_missing"
    assert await _stored(db, case) == 0


async def test_a_repeat_can_be_stored_as_a_correction(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    case = await started(client, "006-dd06")
    await _set_rule(
        db,
        {"parts": ["event_type", "subject.ident"], "on_duplicate": "accept_as_correction"},
    )
    first = await post(client, _validated(case))
    second = await post(client, _validated(case))
    third = await post(client, _validated(case))
    assert [r.status_code for r in (first, second, third)] == [202, 202, 202]
    assert len({r.json()["inbox_uid"] for r in (first, second, third)}) == 3
    keys = (
        (
            await db.exec_driver_sql(
                "SELECT dedupe_key FROM runtime.event_inbox "
                f"WHERE event_type = '{TYPE}' AND onboarding_case_uid = '{case}' "
                "ORDER BY received_at"
            )
        )
        .scalars()
        .all()
    )
    assert keys[1] == f"{keys[0]}#2" and keys[2] == f"{keys[0]}#3"


async def test_a_rule_the_runner_cannot_apply_is_a_500_with_its_own_code(
    client: httpx.AsyncClient, db: AsyncConnection
) -> None:
    case = await started(client, "006-dd07")
    await _set_rule(db, {"parts": ["payload.email"]})
    response = await post(client, _validated(case))
    assert response.status_code == 500
    assert response.json()["error"]["code"] == "dedupe_rule_invalid"
    assert await _stored(db, case) == 0
