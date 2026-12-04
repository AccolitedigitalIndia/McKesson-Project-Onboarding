from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

import httpx
from mckesson_db import normalize_url
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from tests.integration.test_create_get import external, internal

NewTenant = Callable[..., Awaitable[str]]
NINETY = {"days": 90}  # there is no built-in window: every call says how many days


async def _age(
    database_url: str, uid: str, *, last_login_days: int | None, created_days: int
) -> None:
    """Set a user's last sign-in and creation time to so many days ago."""
    now = datetime.now(UTC)
    engine = create_async_engine(normalize_url(database_url))
    async with engine.begin() as conn:
        await conn.execute(
            text(
                'UPDATE onboard."user" SET last_login_at = :login, created_at = :created '
                "WHERE uid = :uid"
            ),
            {
                "uid": uid,
                "login": None if last_login_days is None else now - timedelta(days=last_login_days),
                "created": now - timedelta(days=created_days),
            },
        )
    await engine.dispose()


async def _make(client: httpx.AsyncClient, email: str) -> str:
    return (await client.post("/users", json=internal(email))).json()["uid"]


async def test_lists_only_users_without_a_sign_in_for_90_days(
    client: httpx.AsyncClient, database_url: str
) -> None:
    stale = await _make(client, "stale@mckesson.com")
    recent = await _make(client, "recent@mckesson.com")
    await _age(database_url, stale, last_login_days=120, created_days=400)
    await _age(database_url, recent, last_login_days=10, created_days=400)

    body = (await client.get("/users/inactive", params=NINETY)).json()

    assert body["days"] == 90
    assert body["total"] == 1
    item = body["items"][0]
    assert item["uid"] == stale
    assert item["days_inactive"] == 120
    assert item["last_login_at"] is not None


async def test_boundary_is_exclusive_of_the_last_day(
    client: httpx.AsyncClient, database_url: str
) -> None:
    inside = await _make(client, "inside@mckesson.com")
    outside = await _make(client, "outside@mckesson.com")
    await _age(database_url, inside, last_login_days=89, created_days=400)
    await _age(database_url, outside, last_login_days=91, created_days=400)

    uids = [u["uid"] for u in (await client.get("/users/inactive", params=NINETY)).json()["items"]]
    assert uids == [outside]


async def test_never_signed_in_counts_from_creation(
    client: httpx.AsyncClient, database_url: str
) -> None:
    old = await _make(client, "old@mckesson.com")
    new = await _make(client, "new@mckesson.com")
    await _age(database_url, old, last_login_days=None, created_days=200)
    await _age(database_url, new, last_login_days=None, created_days=5)

    items = (await client.get("/users/inactive", params=NINETY)).json()["items"]
    assert [u["uid"] for u in items] == [old]
    assert items[0]["last_login_at"] is None
    assert items[0]["days_inactive"] == 200


async def test_disabled_and_invited_users_are_not_listed(
    client: httpx.AsyncClient, database_url: str, new_tenant: NewTenant
) -> None:
    disabled = await _make(client, "disabled@mckesson.com")
    await client.delete(f"/users/{disabled}")
    tenant = await new_tenant()
    invited = (
        await client.post("/users", json={**external(tenant, "inv@acme.com"), "status": "invited"})
    ).json()["uid"]
    for uid in (disabled, invited):
        await _age(database_url, uid, last_login_days=None, created_days=300)

    assert (await client.get("/users/inactive", params=NINETY)).json()["total"] == 0


async def test_days_and_user_type_parameters(
    client: httpx.AsyncClient, database_url: str, new_tenant: NewTenant
) -> None:
    staff = await _make(client, "staff@mckesson.com")
    customer = (await client.post("/users", json=external(await new_tenant()))).json()["uid"]
    await _age(database_url, staff, last_login_days=40, created_days=300)
    await _age(database_url, customer, last_login_days=40, created_days=300)

    assert (await client.get("/users/inactive", params=NINETY)).json()["total"] == 0
    both = (await client.get("/users/inactive", params={"days": 30})).json()
    assert both["days"] == 30
    assert both["total"] == 2
    only_staff = (
        await client.get("/users/inactive", params={"days": 30, "user_type": "internal"})
    ).json()
    assert [u["uid"] for u in only_staff["items"]] == [staff]
    assert only_staff["items"][0]["tenant_uids"]


async def test_longest_inactive_first_and_paged(
    client: httpx.AsyncClient, database_url: str
) -> None:
    uids = [await _make(client, f"u{i}@mckesson.com") for i in range(3)]
    for uid, days in zip(uids, (100, 300, 200), strict=True):
        await _age(database_url, uid, last_login_days=days, created_days=400)

    first = (await client.get("/users/inactive", params={**NINETY, "limit": 2})).json()
    second = (
        await client.get("/users/inactive", params={**NINETY, "limit": 2, "offset": 2})
    ).json()
    assert first["total"] == 3
    assert [u["uid"] for u in first["items"] + second["items"]] == [uids[1], uids[2], uids[0]]


async def test_invalid_parameters_are_422_and_inactive_is_not_a_uid(
    client: httpx.AsyncClient,
) -> None:
    assert (await client.get("/users/inactive", params={"days": 0})).status_code == 422
    assert (await client.get("/users/inactive", params={**NINETY, "limit": 101})).status_code == 422
    assert (await client.get("/users/inactive", params=NINETY)).status_code == 200


async def test_no_days_and_no_configured_window_is_422_days_required(
    client: httpx.AsyncClient,
) -> None:
    response = await client.get("/users/inactive")
    assert response.status_code == 422
    assert response.json()["code"] == "days_required"


async def test_days_has_no_upper_limit(client: httpx.AsyncClient, database_url: str) -> None:
    ancient = await _make(client, "ancient@mckesson.com")
    await _age(database_url, ancient, last_login_days=5000, created_days=6000)

    # Beyond the old 3650 cap. The user last signed in 5000 days ago: listed while the window is
    # clearly shorter than that, not once it is clearly longer. (Exactly 5000 is not asserted: a
    # moment passes between setting the age and asking, so it sits on the boundary.)
    for days, expected in ((3651, 1), (4999, 1), (5001, 0), (6000, 0)):
        body = (await client.get("/users/inactive", params={"days": days})).json()
        assert body["days"] == days
        assert body["total"] == expected, days
    # A window longer than any date: nobody, and no crash.
    huge = await client.get("/users/inactive", params={"days": 10**12})
    assert huge.status_code == 200
    assert huge.json()["total"] == 0
