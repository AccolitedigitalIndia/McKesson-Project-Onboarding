# ruff: noqa: E501
"""onboard.user_okta_status_event: the Okta lifecycle history of a user (MPL344-D1)."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncConnection
from testing.helpers import must_fail, new_tenant, new_user, scalar

_INSERT = (
    "INSERT INTO onboard.user_okta_status_event "
    "(user_uid, okta_event_id, event_type, okta_user_id, occurred_at, status_before, "
    "status_after, outcome) "
    "VALUES (:u, :e, 'user.lifecycle.suspend', '00uX', now(), :before, :after, :outcome)"
)


async def _user(conn: AsyncConnection) -> str:
    return await new_user(conn, "external", await new_tenant(conn, "OKTAEV"))


async def _insert(
    conn: AsyncConnection,
    user: str,
    event: str,
    *,
    before: str = "active",
    after: str = "disabled",
    outcome: str = "applied",
) -> None:
    from sqlalchemy import text

    await conn.execute(
        text(_INSERT), {"u": user, "e": event, "before": before, "after": after, "outcome": outcome}
    )


async def test_an_event_is_kept_once_a_redelivery_is_refused(conn: AsyncConnection) -> None:
    user = await _user(conn)
    await _insert(conn, user, "evt-1")

    await must_fail(
        conn,
        _INSERT,
        "user_okta_status_event_okta_event_id_uk",
        u=user,
        e="evt-1",
        before="active",
        after="disabled",
        outcome="applied",
    )


async def test_statuses_and_outcomes_outside_the_known_set_are_refused(
    conn: AsyncConnection,
) -> None:
    user = await _user(conn)

    for check, params in (
        ("status_before_ck", {"before": "gone", "after": "active", "outcome": "applied"}),
        ("status_after_ck", {"before": "active", "after": "gone", "outcome": "applied"}),
        ("outcome_ck", {"before": "active", "after": "active", "outcome": "ignored"}),
    ):
        await must_fail(conn, _INSERT, check, u=user, e=f"evt-{check}", **params)


async def test_factors_reset_at_starts_empty_and_can_be_set(conn: AsyncConnection) -> None:
    from sqlalchemy import text

    user = await _user(conn)
    await _insert(conn, user, "evt-2")
    assert (
        await scalar(
            conn,
            "SELECT factors_reset_at FROM onboard.user_okta_status_event WHERE okta_event_id = 'evt-2'",
        )
        is None
    )

    await conn.execute(
        text(
            "UPDATE onboard.user_okta_status_event SET factors_reset_at = now() "
            "WHERE okta_event_id = 'evt-2'"
        )
    )

    assert (
        await scalar(
            conn,
            "SELECT factors_reset_at IS NOT NULL FROM onboard.user_okta_status_event "
            "WHERE okta_event_id = 'evt-2'",
        )
        is True
    )


async def test_deleting_a_user_deletes_their_history(conn: AsyncConnection) -> None:
    from sqlalchemy import text

    user = await _user(conn)
    await _insert(conn, user, "evt-3")
    await conn.execute(text("DELETE FROM onboard.user_tenant WHERE user_uid = :u"), {"u": user})

    await conn.execute(text('DELETE FROM onboard."user" WHERE uid = :u'), {"u": user})

    assert (
        await scalar(
            conn,
            "SELECT count(*) FROM onboard.user_okta_status_event WHERE okta_event_id = 'evt-3'",
        )
        == 0
    )
