"""Resending a dead-lettered action wakes its case (MPL-1064); a failed or missing wake never
fails the resend."""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from sqlalchemy.ext.asyncio import AsyncConnection

from itests.test_evaluation import begin
from itests.test_event_api import build_client  # noqa: F401  (fixtures)
from itests.test_tenant_scope import _dead_letter


def _app(api: httpx.AsyncClient) -> Any:
    transport: Any = api._transport
    return transport.app


async def _status(db: AsyncConnection, uid: str) -> str:
    return (
        await db.exec_driver_sql(f"SELECT status FROM runtime.outbox_action WHERE uid = '{uid}'")
    ).scalar_one()


async def _case_of(db: AsyncConnection, uid: str) -> str:
    return (
        await db.exec_driver_sql(
            f"SELECT onboarding_case_uid::text FROM runtime.outbox_action WHERE uid = '{uid}'"
        )
    ).scalar_one()


async def test_a_resend_wakes_the_case(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db) as api:
        action = await _dead_letter(db, await begin(api, "006-wake-1"))
        _app(api).state.temporal_client = MagicMock()
        _app(api).state.session_factory = MagicMock()  # no lifespan runs under ASGITransport
        _app(api).state.temporal_settings = MagicMock()
        with (
            patch("app.temporal.wake.wake_case", new=AsyncMock()) as wake,
            patch("app.temporal.wake.load_labels", new=AsyncMock(return_value=None)),
        ):
            resent = await api.post(f"/outbox/{action}/retry")
        assert resent.status_code == 200, resent.text
        assert await _status(db, action) == "pending"
        wake.assert_awaited_once()
        assert wake.await_args.args[2] == await _case_of(db, action)


async def test_a_resend_still_succeeds_when_the_wake_fails(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db) as api:
        action = await _dead_letter(db, await begin(api, "006-wake-2"))
        _app(api).state.temporal_client = MagicMock()
        _app(api).state.session_factory = MagicMock()  # no lifespan runs under ASGITransport
        _app(api).state.temporal_settings = MagicMock()
        with (
            patch("app.temporal.wake.wake_case", new=AsyncMock(side_effect=RuntimeError("down"))),
            patch("app.temporal.wake.load_labels", new=AsyncMock(return_value=None)),
        ):
            resent = await api.post(f"/outbox/{action}/retry")
        assert resent.status_code == 200, resent.text
        assert await _status(db, action) == "pending"


async def test_a_resend_without_a_temporal_client_still_succeeds(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db) as api:
        action = await _dead_letter(db, await begin(api, "006-wake-3"))
        _app(api).state.temporal_client = None
        with patch("app.temporal.wake.wake_case", new=AsyncMock()) as wake:
            resent = await api.post(f"/outbox/{action}/retry")
        assert resent.status_code == 200, resent.text
        assert await _status(db, action) == "pending"
        wake.assert_not_awaited()
