"""The Step 2 settings through the Configurator: read, save into a draft, refuse what is not
allowed, keep the old value. Everything runs in a transaction that is rolled back."""

from __future__ import annotations

from typing import Any

import httpx

from app import step2_settings as step2
from itests.test_evaluation import one  # noqa: F401  (loads the shared fixtures)

BASE = "/configurator/step2-settings"


async def settings(client: httpx.AsyncClient) -> dict[str, Any]:  # noqa: F811
    got = await client.get(BASE)
    assert got.status_code == 200, got.text
    body: dict[str, Any] = got.json()
    return body


async def test_the_current_values_are_returned(client: httpx.AsyncClient) -> None:  # noqa: F811
    got = await settings(client)
    assert got["current"]["reach_out_after"] == "48 hours"
    assert got["current"]["lock_out_after"] == "72 hours"
    assert got["draft"] is None
    # nothing saved yet: the built-in defaults, and the answer says so
    assert got["link_lifetime_hours"] == step2.DEFAULT_LINK_LIFETIME_HOURS
    assert got["link_lifetime_is_default"] is True
    assert got["sender"] == step2.DEFAULT_SENDER and got["sender_is_default"] is True


async def test_new_timers_go_into_a_draft_and_the_live_version_keeps_its_own(
    client: httpx.AsyncClient,  # noqa: F811
) -> None:
    put = await client.put(
        f"{BASE}/timers", json={"reach_out_after": "24 hours", "lock_out_after": "96 hours"}
    )
    assert put.status_code == 200, put.text
    assert put.json()["created"] is True
    got = await settings(client)
    assert got["draft"]["reach_out_after"] == "24 hours"
    assert got["draft"]["lock_out_after"] == "96 hours"
    assert got["current"]["reach_out_after"] == "48 hours", "a running onboarding keeps its times"
    # the draft validates, and the same draft is edited again (no second draft)
    version = put.json()["version_id"]
    assert (await client.post(f"/configurator/versions/{version}/validate")).json()["valid"]
    again = await client.put(
        f"{BASE}/timers", json={"reach_out_after": "36 hours", "lock_out_after": "96 hours"}
    )
    assert again.json()["version_id"] == version and again.json()["created"] is False


async def test_a_change_is_logged_with_the_old_value(
    client: httpx.AsyncClient,  # noqa: F811
) -> None:
    await client.put(
        f"{BASE}/timers", json={"reach_out_after": "24 hours", "lock_out_after": "96 hours"}
    )
    history = (await client.get(f"{BASE}/history")).json()
    changes = {(h["setting"], h["old"], h["new"]) for h in history}
    assert ("reach_out", "48 hours", "24 hours") in changes
    assert ("lock_out", "72 hours", "96 hours") in changes


async def test_a_reach_out_later_than_the_lock_out_is_refused_with_the_reason(
    client: httpx.AsyncClient,  # noqa: F811
) -> None:
    put = await client.put(
        f"{BASE}/timers", json={"reach_out_after": "100 hours", "lock_out_after": "72 hours"}
    )
    assert put.status_code == 422
    assert put.json()["error"]["code"] == "step2_setting_not_valid"
    assert "earlier than the lock-out" in put.json()["error"]["message"]
    assert (await settings(client))["draft"] is None, "nothing was saved"


async def test_a_time_of_zero_or_a_non_time_is_refused(
    client: httpx.AsyncClient,  # noqa: F811
) -> None:
    for bad in ("0 hours", "soon"):
        put = await client.put(
            f"{BASE}/timers", json={"reach_out_after": bad, "lock_out_after": "72 hours"}
        )
        assert put.status_code == 422, bad
        assert put.json()["error"]["code"] == "step2_setting_not_valid"
    assert (await settings(client))["draft"] is None


async def test_the_link_lifetime_is_saved_and_the_old_value_is_kept(
    client: httpx.AsyncClient,  # noqa: F811
) -> None:
    first = await client.put(f"{BASE}/link-lifetime", json={"value": "240"})
    assert first.status_code == 200, first.text
    second = await client.put(
        f"{BASE}/link-lifetime", json={"value": "120", "reason": "shorter links"}
    )
    assert second.status_code == 200, second.text
    got = await settings(client)
    assert got["link_lifetime_hours"] == 120 and got["link_lifetime_is_default"] is False
    lifetime = [
        h for h in (await client.get(f"{BASE}/history")).json() if "lifetime" in h["setting"]
    ]
    # (the test runs in one transaction, so both rows share a timestamp: compare without order)
    assert {(h["old"], h["new"], h["reason"]) for h in lifetime} == {
        ("240", "120", "shorter links"),
        (None, "240", None),
    }


async def test_a_link_lifetime_shorter_than_the_reach_out_time_is_refused(
    client: httpx.AsyncClient,  # noqa: F811
) -> None:
    put = await client.put(f"{BASE}/link-lifetime", json={"value": "24"})  # reach-out is 48 hours
    assert put.status_code == 422
    assert "link lifetime" in put.json()["error"]["message"]
    assert (await settings(client))["link_lifetime_is_default"] is True


async def test_a_bad_link_lifetime_is_refused(client: httpx.AsyncClient) -> None:  # noqa: F811
    for bad in ("0", "-1", "two days"):
        put = await client.put(f"{BASE}/link-lifetime", json={"value": bad})
        assert put.status_code == 422, bad


async def test_timers_that_do_not_fit_the_saved_link_lifetime_are_refused(
    client: httpx.AsyncClient,  # noqa: F811
) -> None:
    assert (await client.put(f"{BASE}/link-lifetime", json={"value": "60"})).status_code == 200
    put = await client.put(
        f"{BASE}/timers", json={"reach_out_after": "70 hours", "lock_out_after": "90 hours"}
    )
    assert put.status_code == 422 and "link lifetime" in put.json()["error"]["message"]


async def test_the_sender_is_saved_and_read_back(client: httpx.AsyncClient) -> None:  # noqa: F811
    put = await client.put(f"{BASE}/sender", json={"value": "  McKesson Onboarding  "})
    assert put.status_code == 200, put.text
    got = await settings(client)
    assert got["sender"] == "McKesson Onboarding" and got["sender_is_default"] is False
    assert (await client.put(f"{BASE}/sender", json={"value": "   "})).status_code == 422


async def test_the_generic_action_editor_cannot_get_round_the_rules(
    client: httpx.AsyncClient,  # noqa: F811
) -> None:
    await client.put(
        f"{BASE}/timers", json={"reach_out_after": "24 hours", "lock_out_after": "96 hours"}
    )
    draft = (await settings(client))["draft"]["version_id"]
    version = (await client.get(f"/configurator/versions/{draft}")).json()
    s02 = next(s for s in version["steps"] if s["code"] == "S02")
    reach = next(a for a in s02["actions"] if a["params"].get("event") == step2.REACH_OUT_EVENT)
    zero = await client.patch(
        f"/configurator/actions/{reach['id']}",
        json={"params": {**reach["params"], "after": "0 hours"}},
    )
    assert zero.status_code == 422 and zero.json()["error"]["code"] == "step2_setting_not_valid"
    late = await client.patch(
        f"/configurator/actions/{reach['id']}",
        json={"params": {**reach["params"], "after": "200 hours"}},
    )
    assert late.status_code == 422 and "lock-out" in late.json()["error"]["message"]
    fine = await client.patch(
        f"/configurator/actions/{reach['id']}",
        json={"params": {**reach["params"], "after": "30 hours"}},
    )
    assert fine.status_code == 200, fine.text


async def test_an_edit_of_an_action_that_schedules_nothing_is_not_read_as_a_timer(
    client: httpx.AsyncClient,  # noqa: F811
) -> None:
    """Only the params of a ``schedule_event`` (they name an ``event``) are checked as a time:
    another action's params may carry an ``after`` of their own."""
    await client.put(
        f"{BASE}/timers", json={"reach_out_after": "24 hours", "lock_out_after": "96 hours"}
    )
    draft = (await settings(client))["draft"]["version_id"]
    version = (await client.get(f"/configurator/versions/{draft}")).json()
    other = next(
        a for step in version["steps"] for a in step["actions"] if "event" not in a["params"]
    )
    edited = await client.patch(
        f"/configurator/actions/{other['id']}",
        json={"params": {**other["params"], "after": "not a time"}},
    )
    assert edited.status_code == 200, edited.text
