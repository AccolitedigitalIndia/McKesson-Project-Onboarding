"""Matching a caller the session names no row for to its existing row (no database needed:
the lookup is a stub). Shared by both BFFs."""

from __future__ import annotations

import asyncio
import uuid

import pytest
from authz_core.types import Caller
from fastapi import HTTPException
from mckesson_logging import AccessDenied
from structlog.testing import capture_logs

from session_login.identity_rows import caller_with_user_row

UID = uuid.uuid4()


def _caller(user_type: str | None = "internal") -> Caller:
    return Caller(
        user_uid=None,
        user_type=user_type,
        tenant_uids=frozenset(),
        session_uid=None,
        idp_user_id="00u1",
        trusted_service=False,
    )


async def _match(lookup, email: str | None = "a@mck.test", **kw) -> Caller:  # type: ignore[no-untyped-def]
    return await caller_with_user_row(
        _caller(**kw), email=email, lookup=lookup, route="/x", method="GET"
    )


async def test_one_row_is_the_callers_row() -> None:
    async def lookup(email: str, user_type: str, idp_user_id: str = "") -> list[uuid.UUID]:
        assert (email, user_type) == ("a@mck.test", "internal")
        return [UID]

    assert (await _match(lookup)).user_uid == UID


async def test_the_callers_okta_id_reaches_the_lookup() -> None:
    seen: list[tuple[str, str, str]] = []

    async def lookup(email: str, user_type: str, idp_user_id: str = "") -> list[uuid.UUID]:
        seen.append((email, user_type, idp_user_id))
        return [UID]

    await _match(lookup)  # the test caller is signed in as Okta user 00u1
    assert seen == [("a@mck.test", "internal", "00u1")]


@pytest.mark.parametrize("rows", [[], [uuid.uuid4(), uuid.uuid4()]])
async def test_no_row_or_two_rows_is_one_logged_403_never_an_allow(rows: list[uuid.UUID]) -> None:
    async def lookup(email: str, user_type: str, idp_user_id: str = "") -> list[uuid.UUID]:
        return rows

    with capture_logs() as logs, pytest.raises(AccessDenied) as e:
        await _match(lookup)
    assert e.value.status_code == 403 and e.value.logged is True
    denied = [x for x in logs if x["event"] == "access_denied"]
    assert len(denied) == 1
    assert denied[0]["reason"] == ("no_user_row" if not rows else "user_ambiguous")
    assert "a@mck.test" not in str(logs)  # ids and a reason, never the email


@pytest.mark.parametrize("email", [None, "", "  "])
async def test_no_email_never_reaches_the_database(email: str | None) -> None:
    async def lookup(email: str, user_type: str, idp_user_id: str = "") -> list[uuid.UUID]:
        raise AssertionError("must not be called")

    with pytest.raises(AccessDenied):
        await _match(lookup, email=email)


async def test_a_caller_without_a_type_is_refused() -> None:
    async def lookup(email: str, user_type: str, idp_user_id: str = "") -> list[uuid.UUID]:
        raise AssertionError("must not be called")

    with pytest.raises(AccessDenied):
        await _match(lookup, user_type=None)


async def test_a_store_error_is_503_logged_by_type_only() -> None:
    async def lookup(email: str, user_type: str, idp_user_id: str = "") -> list[uuid.UUID]:
        raise RuntimeError("password=hunter2 in the message")

    with capture_logs() as logs, pytest.raises(HTTPException) as e:
        await _match(lookup)
    assert e.value.status_code == 503
    assert "hunter2" not in str(logs)
    assert [x["error"] for x in logs if x["event"] == "user_lookup_failed"] == ["RuntimeError"]
    # One line for the failed read, by type, with the reason; no second access_denied line.
    assert [x["reason"] for x in logs if x["event"] == "user_lookup_failed"] == [
        "user_lookup_failed"
    ]
    assert [x for x in logs if x["event"] == "access_denied"] == []


async def test_a_hung_store_is_503() -> None:
    async def lookup(email: str, user_type: str, idp_user_id: str = "") -> list[uuid.UUID]:
        await asyncio.sleep(10)
        return [UID]

    with pytest.raises(HTTPException) as e:
        await caller_with_user_row(
            _caller(), email="a@mck.test", lookup=lookup, route="/x", method="GET", timeout=0.05
        )
    assert e.value.status_code == 503
