"""The client of the configurator-service: what it asks, what it keeps, and when it gives up.

No network: an ``httpx.MockTransport`` plays the service, and a fake clock moves time.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

import httpx
import pytest

from app import config_client
from app.config_client import BATCH, ConfigUnavailable, ConfiguratorServiceClient

STEP = str(uuid.uuid4())
VERSION = uuid.uuid4()


class Service:
    """A configurator-service that counts its calls."""

    def __init__(self) -> None:
        self.calls: list[httpx.Request] = []
        self.status = 200
        self.etag = '"v1"'
        self.snapshot_status = "published"
        self.hash_matches = True

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        if self.status != 200:
            return httpx.Response(self.status)
        path = request.url.path
        if path.endswith("/snapshot"):
            return httpx.Response(
                200,
                json={
                    "version_uid": str(VERSION),
                    "status": self.snapshot_status,
                    "sha256": "ab",
                    "hash_matches": self.hash_matches,
                    "snapshot": {"steps": []},
                },
            )
        if path.endswith("/current-workflow-version"):
            return httpx.Response(200, json={"workflow_version_uid": str(VERSION)})
        if path == "/workflow-steps":
            uids = request.url.params["uids"].split(",")
            return httpx.Response(
                200,
                json=[
                    {"uid": u, "code": "S01", "step_key": "k", "name": "n", "scope": "onboarding"}
                    for u in uids
                ],
                headers={"etag": self.etag},
            )
        if path == "/data-fields":
            keys = request.url.params["keys"].split(",")
            return httpx.Response(
                200,
                json=[
                    {
                        "uid": str(uuid.uuid4()),
                        "field_key": k,
                        "label": k,
                        "data_type": "text",
                        "is_pii": False,
                    }
                    for k in keys
                    if k != "absent"
                ],
            )
        if path.startswith("/event-definitions/"):
            return httpx.Response(
                200,
                json={
                    "uid": str(uuid.uuid4()),
                    "event_type": path.rsplit("/", 1)[1],
                    "source_system": "x",
                    "statuses": None,
                    "description": None,
                    "prerequisite_actions": [],
                },
                headers={"etag": self.etag},
            )
        if path == "/parameters/missing":
            return httpx.Response(404)
        if path.startswith("/parameters/"):
            if request.headers.get("if-none-match") == self.etag:
                return httpx.Response(304)
            return httpx.Response(
                200,
                json={"param_key": "k", "config_scope": "foundation", "value_text": "7"},
                headers={"etag": self.etag},
            )
        return httpx.Response(404)


class Clock:
    now = 0.0

    def __call__(self) -> float:
        return self.now


def _client(service: Service, clock: Clock) -> ConfiguratorServiceClient:
    return ConfiguratorServiceClient.from_config(
        base_url="http://configurator",
        service_token="t" * 24,
        transport=httpx.MockTransport(service),
        clock=clock,
    )


async def test_the_key_goes_with_every_call() -> None:
    service, clock = Service(), Clock()
    client = _client(service, clock)
    await client.parameter("k", VERSION)
    assert service.calls[0].headers["x-service-token"] == "t" * 24
    await client.aclose()


async def test_a_published_snapshot_is_kept_for_good() -> None:
    service, clock = Service(), Clock()
    client = _client(service, clock)
    first = await client.snapshot(VERSION)
    clock.now = 10_000_000
    again = await client.snapshot(VERSION)
    assert first == again and first is not None and first.sha256 == "ab"
    assert len(service.calls) == 1
    await client.aclose()


async def test_a_retired_snapshot_is_kept_for_good() -> None:
    # cases started on a version keep reading its snapshot after a later release retires it: asking
    # again on every evaluation ran the QA runner out of memory
    service, clock = Service(), Clock()
    service.snapshot_status = "retired"
    client = _client(service, clock)
    first = await client.snapshot(VERSION)
    clock.now = 10_000_000
    again = await client.snapshot(VERSION)
    assert first == again and first is not None and first.status == "retired"
    assert len(service.calls) == 1
    await client.aclose()


@pytest.mark.parametrize("status", ["published", "retired"])
async def test_a_snapshot_whose_hash_does_not_match_is_never_kept(status: str) -> None:
    service, clock = Service(), Clock()
    service.snapshot_status = status
    service.hash_matches = False
    client = _client(service, clock)
    await client.snapshot(VERSION)
    await client.snapshot(VERSION)
    assert len(service.calls) == 2
    await client.aclose()


async def test_a_draft_snapshot_is_never_kept() -> None:
    service, clock = Service(), Clock()
    service.snapshot_status = "draft"
    client = _client(service, clock)
    await client.snapshot(VERSION)
    await client.snapshot(VERSION)
    assert len(service.calls) == 2
    await client.aclose()


async def test_the_current_version_is_asked_every_time() -> None:
    service, clock = Service(), Clock()
    client = _client(service, clock)
    ct = uuid.uuid4()
    await client.current_version_uid(ct)
    await client.current_version_uid(ct)
    assert len(service.calls) == 2
    await client.aclose()


async def test_a_slow_answer_is_kept_for_a_minute_then_renewed_by_a_304() -> None:
    service, clock = Service(), Clock()
    client = _client(service, clock)
    assert await client.parameter("k", VERSION) == "7"
    clock.now = 30
    assert await client.parameter("k", VERSION) == "7"
    assert len(service.calls) == 1  # still fresh
    clock.now = 61
    assert await client.parameter("k", VERSION) == "7"
    assert len(service.calls) == 2
    assert service.calls[1].headers["if-none-match"] == '"v1"'  # answered by a 304
    clock.now = 100
    await client.parameter("k", VERSION)
    assert len(service.calls) == 2  # the 304 renewed it
    await client.aclose()


async def test_a_long_batch_is_asked_in_parts_of_the_services_limit() -> None:
    service, clock = Service(), Clock()
    client = _client(service, clock)
    uids = {uuid.uuid4() for _ in range(BATCH + 5)}
    found = await client.steps(uids)
    assert set(found) == uids
    assert [len(c.url.params["uids"].split(",")) for c in service.calls] == [BATCH, 5]
    await client.aclose()


async def test_a_missing_row_is_none_not_an_error() -> None:
    service, clock = Service(), Clock()
    client = _client(service, clock)
    assert await client.reason_code_uid("hold", "nope") is None
    await client.aclose()


@pytest.mark.parametrize("status", [401, 403, 500, 503])
async def test_a_refusal_or_a_failure_is_config_unavailable(status: int) -> None:
    service, clock = Service(), Clock()
    service.status = status
    client = _client(service, clock)
    with pytest.raises(ConfigUnavailable) as caught:
        await client.parameter("k", VERSION)
    assert caught.value.status_code == 503 and caught.value.code == "config_unavailable"
    await client.aclose()


async def test_an_unreachable_service_is_config_unavailable() -> None:
    def down(request: httpx.Request) -> Any:
        raise httpx.ConnectError("refused")

    client = ConfiguratorServiceClient.from_config(
        base_url="http://configurator",
        service_token="t" * 24,
        transport=httpx.MockTransport(down),
    )
    with pytest.raises(ConfigUnavailable):
        await client.parameter("k", VERSION)
    await client.aclose()


def test_a_batch_carries_at_most_a_hundred_ids_so_the_query_string_stays_small() -> None:
    assert BATCH == 100  # a uuid is 37 characters in the query: 100 of them are about 3.7 KB


async def test_a_batch_asks_only_for_what_is_not_kept() -> None:
    service, clock = Service(), Clock()
    client = _client(service, clock)
    a, b, c = (uuid.uuid4() for _ in range(3))
    await client.steps({a, b})
    found = await client.steps({b, c})  # b is kept: only c is asked
    assert set(found) == {b, c}
    assert [sorted(r.url.params["uids"].split(",")) for r in service.calls] == [
        sorted([str(a), str(b)]),
        [str(c)],
    ]
    await client.steps({a, b, c})
    assert len(service.calls) == 2  # all kept now
    await client.aclose()


async def test_a_batch_row_expires_on_its_own_and_is_asked_again() -> None:
    service, clock = Service(), Clock()
    client = _client(service, clock)
    a = uuid.uuid4()
    await client.steps({a})
    clock.now = 61
    await client.steps({a})
    assert len(service.calls) == 2
    await client.aclose()


async def test_a_key_the_service_has_no_row_for_is_kept_as_absent_for_a_minute() -> None:
    service, clock = Service(), Clock()
    client = _client(service, clock)
    assert await client.data_fields_by_key(["real", "absent"]) == {
        "real": (await client.data_fields_by_key(["real"]))["real"]
    }
    asked = len(service.calls)
    assert await client.data_fields_by_key(["absent"]) == {}
    assert len(service.calls) == asked, "the absence is kept, not asked again"
    clock.now = 61
    await client.data_fields_by_key(["absent"])
    assert len(service.calls) == asked + 1, "and only for a minute"
    await client.aclose()


async def test_a_404_for_an_optional_parameter_is_kept_for_a_minute() -> None:
    service, clock = Service(), Clock()
    client = _client(service, clock)
    assert await client.parameter("missing", None) is None
    assert await client.parameter("missing", None) is None
    assert len(service.calls) == 1
    clock.now = 61
    assert await client.parameter("missing", None) is None
    assert len(service.calls) == 2
    await client.aclose()


async def test_the_cache_is_bounded_and_drops_the_one_used_longest_ago() -> None:
    service, clock = Service(), Clock()
    client = _client(service, clock)
    client.max_kept = 3
    for key in ("a", "b", "c", "d", "e"):
        await client.parameter(key, None)
    assert len(client._kept) == 3
    asked = len(service.calls)
    await client.parameter("e", None)
    assert len(service.calls) == asked, "the newest is still kept"
    await client.parameter("a", None)
    assert len(service.calls) == asked + 1, "the oldest was dropped"
    await client.aclose()


async def test_entries_that_expired_long_ago_are_swept() -> None:
    service, clock = Service(), Clock()
    client = _client(service, clock)
    for key in ("a", "b", "c"):
        await client.parameter(key, None)
    assert len(client._kept) == 3
    clock.now = 200  # well past the minute and the grace period
    await client.parameter("d", None)
    assert list(client._kept) == ["/parameters/d?"]
    await client.aclose()


async def test_callers_asking_the_same_cold_thing_at_once_share_one_call() -> None:
    service, clock = Service(), Clock()
    client = _client(service, clock)
    answers = await asyncio.gather(*(client.parameter("k", VERSION) for _ in range(8)))
    assert answers == ["7"] * 8
    assert len(service.calls) == 1
    uids = {uuid.uuid4() for _ in range(3)}
    both = await asyncio.gather(client.steps(uids), client.steps(uids))
    assert both[0].keys() == both[1].keys() == uids
    assert len(service.calls) == 2, "one more call for the batch, not two"
    await client.aclose()


async def test_a_failed_shared_call_fails_all_who_waited_and_is_asked_again_next_time() -> None:
    service, clock = Service(), Clock()
    service.status = 503
    client = _client(service, clock)
    results = await asyncio.gather(
        *(client.parameter("k", VERSION) for _ in range(3)), return_exceptions=True
    )
    assert all(isinstance(r, ConfigUnavailable) for r in results)
    assert len(service.calls) == 1
    service.status = 200
    assert await client.parameter("k", VERSION) == "7", "the failure was not kept"
    await client.aclose()


async def test_the_current_version_is_never_shared_between_callers_either() -> None:
    service, clock = Service(), Clock()
    client = _client(service, clock)
    ct = uuid.uuid4()
    await asyncio.gather(client.current_version_uid(ct), client.current_version_uid(ct))
    assert len(service.calls) == 2
    await client.aclose()


async def test_event_definitions_are_kept_for_fifteen_seconds_the_rest_for_a_minute() -> None:
    """What an administrator switches off to stop an intake takes effect within 15 seconds."""
    service, clock = Service(), Clock()
    client = _client(service, clock)
    await client.event_definition("start.event")
    await client.parameter("k", VERSION)
    assert len(service.calls) == 2
    clock.now = 16
    await client.event_definition("start.event")
    await client.parameter("k", VERSION)
    assert [c.url.path for c in service.calls[2:]] == ["/event-definitions/start.event"]
    await client.aclose()


async def test_the_refusal_log_names_the_route_not_the_ids(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    service, clock = Service(), Clock()
    service.status = 403
    client = _client(service, clock)
    uid = uuid.uuid4()
    logged: list[tuple[str, dict[str, Any]]] = []

    class Recorder:
        def __getattr__(self, level: str) -> Any:
            return lambda event, **fields: logged.append((event, fields))

    monkeypatch.setattr(config_client, "log", Recorder())
    with pytest.raises(ConfigUnavailable):
        await client.steps({uid})
    refused = [fields for event, fields in logged if event == "configurator_call_refused"]
    assert refused == [{"path": "/workflow-steps", "status_code": 403}]
    await client.aclose()
