"""The onboarding settings in the runner (MPL-1081 / MPL-1082): the client and its cache, the
snapshot
overlay, the lookup plan and its send-budget clamp, the lookup sender (timeout, tries, wait,
switched off), and the notification mapping. Fakes only: the real services are in
itests/test_onboarding_settings.py.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from collections.abc import Mapping
from types import SimpleNamespace
from typing import Any, cast

import httpx
import pytest
from shared_api.onboarding_settings import (
    DEFAULTS,
    CurrentSettings,
    LookupSetting,
    OnboardingSettings,
    ReleaseCheck,
    defaults,
)
from structlog.testing import capture_logs
from workflow_engine.snapshot import Snapshot
from workflow_engine.snapshot.models import Action, Fact, Step

from app.adapters.base import AdapterContext, AdapterError
from app.adapters.catalog import OperationPolicy
from app.adapters.factory import AdapterFactory
from app.adapters.lookups import HibccLookup, LexisNexisLookup
from app.clients import OnboardingSettingsClient, ServiceClients, StaticOnboardingSettings
from app.clients.errors import ServiceUnavailable
from app.clients.onboarding_settings import read_settings
from app.config import Settings
from app.errors import ApiError, is_outage
from app.executor.base import SendContext
from app.executor.senders import notice as notice_module
from app.executor.senders.adapter import CallAdapterPayload, CallAdapterSender
from app.executor.senders.notice import SendNoticePayload, SendNoticeSender
from app.executor.services import ExecutorServices
from app.onboarding_settings_overlay import (
    MANDATORY_FACT,
    LookupPlan,
    apply_onboarding_settings,
    lookup_plan,
)

DEFAULT_LIST = list(DEFAULTS.required_fields)
TOKEN = "k" * 24


# ------------------------------------------------------------------------------ the snapshot
def snapshot() -> Snapshot:
    review = {
        "title": "Sales review",
        "context": {
            "Missing fields": {"missing": list(DEFAULT_LIST)},
            "Contact email": {"missing": ["primary_contact_email"]},
        },
        "answers": [{"status": "corrected", "ask_values": list(DEFAULT_LIST)}],
    }
    return Snapshot(
        workflow_key="onboarding_v2",
        version_no=3,
        rule_versions=[],
        sla_targets=[],
        facts=[
            Fact(
                fact_key=MANDATORY_FACT,
                label="x",
                scope="onboarding",
                expression={"all": [{"value_present": f} for f in DEFAULT_LIST]},
            ),
            Fact(fact_key="other", label="x", scope="onboarding", expression={"fact": "never"}),
        ],
        steps=[
            Step(
                code="S01",
                step_key="s1",
                name="Step 1",
                scope="onboarding",
                who=["system"],
                enabled=True,
                done_when={"fact": "never"},
                dependencies=[],
                actions=[
                    Action(position=1, fires_when="x", action_type="create_task", params=review),
                    Action(position=2, fires_when="x", action_type="send_notice", params={}),
                ],
                clock_events=[],
            )
        ],
        parameters={},
        data_fields=[],
        document_types=[],
        calendars=[],
    )


def settings_with(**changes: Any) -> OnboardingSettings:
    return defaults().model_copy(update=changes)


def mandatory(snap: Snapshot) -> list[str]:
    return [i["value_present"] for i in snap.fact(MANDATORY_FACT).expression["all"]]


def test_the_default_list_gives_the_same_snapshot_object() -> None:
    snap = snapshot()
    assert apply_onboarding_settings(snap, defaults()) is snap


def test_a_changed_list_replaces_the_fact_and_the_review_lists() -> None:
    snap = snapshot()
    new = ["legal_name", "address", "npi"]
    changed = apply_onboarding_settings(snap, settings_with(required_fields=new))
    assert mandatory(changed) == new
    params = changed.step("S01").actions[0].params
    assert params["context"]["Missing fields"] == {"missing": new}
    assert params["answers"][0]["ask_values"] == new
    # only the mandatory list is rewritten: the contact email line is another list
    assert params["context"]["Contact email"] == {"missing": ["primary_contact_email"]}
    assert changed.step("S01").actions[1].params == {}
    assert changed.fact("other") == snap.fact("other")


def test_the_cached_snapshot_is_never_changed() -> None:
    snap = snapshot()
    before = snap.model_dump()
    apply_onboarding_settings(snap, settings_with(required_fields=["legal_name"]))
    assert snap.model_dump() == before
    assert mandatory(snap) == DEFAULT_LIST


def test_the_same_list_makes_one_copy() -> None:
    snap = snapshot()
    one = apply_onboarding_settings(snap, settings_with(required_fields=["legal_name"]))
    two = apply_onboarding_settings(snap, settings_with(required_fields=["legal_name"]))
    assert one is two
    other = apply_onboarding_settings(snap, settings_with(required_fields=["address"]))
    assert other is not one and mandatory(other) == ["address"]


def test_a_workflow_without_the_fact_is_served_as_it_is() -> None:
    snap = snapshot().model_copy(update={"facts": []})
    assert apply_onboarding_settings(snap, settings_with(required_fields=["npi"])) is snap


def test_a_fact_of_another_shape_is_logged_and_the_snapshot_served_unchanged() -> None:
    snap = snapshot()
    bad = snap.model_copy(
        update={
            "facts": [
                Fact(fact_key=MANDATORY_FACT, label="x", scope="onboarding", expression={"x": 1})
            ]
        }
    )
    with capture_logs() as logs:
        assert apply_onboarding_settings(bad, settings_with(required_fields=["npi"])) is bad
    assert [e["event"] for e in logs] == ["onboarding_settings_overlay_failed"]
    assert logs[0]["log_level"] == "error"


def test_a_release_check_turned_off_by_hand_is_reported_and_changes_nothing() -> None:
    snap = snapshot()
    off = settings_with(release_check=ReleaseCheck(contact_email_check=False))
    with capture_logs() as logs:
        assert apply_onboarding_settings(snap, off) is snap
    assert [e["event"] for e in logs] == ["release_check_setting_ignored"]
    assert logs[0]["log_level"] == "error"


# ------------------------------------------------------------------------------ the lookup plan
def test_a_setting_that_fits_is_used_as_it_is() -> None:
    plan = lookup_plan(
        LookupSetting(timeout_seconds=30, max_attempts=3, backoff_seconds=5),
        send_budget_seconds=150,
    )
    assert plan == LookupPlan(3, 30.0, 5.0, clamped=False)


def test_a_setting_longer_than_the_budget_loses_attempts_first() -> None:
    # 3 x 60 = 180 > 135: two tries (120) fit
    plan = lookup_plan(LookupSetting(timeout_seconds=60, max_attempts=3), send_budget_seconds=150)
    assert (plan.attempts, plan.timeout_seconds, plan.clamped) == (2, 60.0, True)
    assert plan.worst_case_seconds() <= 135


def test_the_waits_count_against_the_budget() -> None:
    # 2 x 60 + 30 = 150 > 135: one try
    plan = lookup_plan(
        LookupSetting(timeout_seconds=60, max_attempts=2, backoff_seconds=30),
        send_budget_seconds=150,
    )
    assert (plan.attempts, plan.clamped) == (1, True)


def test_one_try_longer_than_the_budget_is_shortened() -> None:
    plan = lookup_plan(LookupSetting(timeout_seconds=100, max_attempts=1), send_budget_seconds=60)
    assert (plan.attempts, plan.timeout_seconds, plan.clamped) == (1, 45.0, True)


# ------------------------------------------------------------------------------ the client
def client_for(handler: Any, *, now: list[float], ttl: float = 10.0) -> OnboardingSettingsClient:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return OnboardingSettingsClient(
        "http://case:8006", TOKEN, http, cache_seconds=ttl, clock=lambda: now[0]
    )


def body(version: int, **changes: Any) -> dict[str, Any]:
    return CurrentSettings(version_no=version, settings=settings_with(**changes)).model_dump(
        mode="json"
    )


async def test_the_settings_are_read_once_per_ttl_with_the_key() -> None:
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json=body(2, required_fields=["npi"]))

    now = [0.0]
    client = client_for(handler, now=now)
    assert (await client.current()).required_fields == ["npi"]
    assert (await client.current()).required_fields == ["npi"]
    assert len(calls) == 1
    assert (calls[0].method, calls[0].url.path) == ("GET", "/onboarding-settings/current")
    assert calls[0].headers["x-service-token"] == TOKEN
    now[0] = 11.0
    await client.current()
    assert len(calls) == 2


async def test_a_new_version_is_seen_after_the_ttl() -> None:
    version = [2]

    def handler(request: httpx.Request) -> httpx.Response:
        fields = ["npi"] if version[0] == 2 else ["address"]
        return httpx.Response(200, json=body(version[0], required_fields=fields))

    now = [0.0]
    client = client_for(handler, now=now)
    assert (await client.current()).required_fields == ["npi"]
    version[0] = 3
    assert (await client.current()).required_fields == ["npi"], "still the cached copy"
    now[0] = 10.5
    assert (await client.current()).required_fields == ["address"]


async def test_only_one_refresh_runs_at_a_time() -> None:
    calls = 0
    gate = asyncio.Event()

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        await gate.wait()
        return httpx.Response(200, json=body(2))

    client = client_for(handler, now=[0.0])
    tasks = [asyncio.create_task(client.current()) for _ in range(5)]
    await asyncio.sleep(0.05)
    gate.set()
    await asyncio.gather(*tasks)
    assert calls == 1


async def test_a_failure_serves_the_last_good_copy_and_says_so() -> None:
    up = [True]

    def handler(request: httpx.Request) -> httpx.Response:
        if up[0]:
            return httpx.Response(200, json=body(2, required_fields=["npi"]))
        return httpx.Response(503)

    now = [0.0]
    client = client_for(handler, now=now)
    await client.current()
    up[0] = False
    now[0] = 20.0
    with capture_logs() as logs:
        assert (await client.current()).required_fields == ["npi"]
    assert "onboarding_settings_stale" in [e["event"] for e in logs]


async def test_with_no_good_copy_ever_it_raises_instead_of_serving_the_defaults() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    client = client_for(handler, now=[0.0])
    with capture_logs() as logs, pytest.raises(ServiceUnavailable):
        await client.current()
    assert "onboarding_settings_unavailable" in [e["event"] for e in logs]


async def test_a_cold_cache_with_the_service_down_is_an_outage_the_queues_defer() -> None:
    """``read_settings`` (what the evaluation, the senders and the milestones route call) turns the
    bare ``ServiceUnavailable`` into the 503 outage error: the inbox and the outbox defer the work
    without counting an attempt (``is_outage``), and the route answers 503, not 500."""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down")

    client = client_for(handler, now=[0.0])
    with pytest.raises(ApiError) as caught:
        await read_settings(client)
    assert caught.value.status_code == 503
    assert caught.value.code == "service_unavailable"
    assert is_outage(caught.value)


async def test_read_settings_passes_a_good_copy_through() -> None:
    client = client_for(
        lambda r: httpx.Response(200, json=body(2, required_fields=["npi"])), now=[0.0]
    )
    assert (await read_settings(client)).required_fields == ["npi"]


async def test_a_failure_with_no_copy_is_remembered_for_the_cache_time() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ConnectError("down")

    now = [0.0]
    client = client_for(handler, now=now)
    for _ in range(5):
        with pytest.raises(ServiceUnavailable):
            await client.current()
    assert calls == 1, "one call, not one per request"
    now[0] = 10.5
    with pytest.raises(ServiceUnavailable):
        await client.current()
    assert calls == 2


async def test_the_copy_is_read_once_the_service_is_back() -> None:
    up = [False]

    def handler(request: httpx.Request) -> httpx.Response:
        if up[0]:
            return httpx.Response(200, json=body(2, required_fields=["npi"]))
        return httpx.Response(503)

    now = [0.0]
    client = client_for(handler, now=now)
    with pytest.raises(ServiceUnavailable):
        await client.current()
    up[0] = True
    now[0] = 10.5
    assert (await client.current()).required_fields == ["npi"]


async def test_an_answer_that_is_not_the_document_counts_as_a_failure() -> None:
    client = client_for(lambda r: httpx.Response(200, json={"nope": 1}), now=[0.0])
    with pytest.raises(ServiceUnavailable):
        await client.current()


async def test_the_defaults_source_makes_no_call() -> None:
    clients = ServiceClients.from_settings(
        Settings(
            database_url="postgresql://x/y",
            case_service_url="http://case:1",
            case_service_token=TOKEN,
            user_service_url="http://user:1",
            user_service_token=TOKEN,
            onboarding_settings_source="defaults",
        )
    )
    assert isinstance(clients.settings_source, StaticOnboardingSettings)
    assert await clients.settings_source.current() == DEFAULTS
    live = ServiceClients.from_settings(
        Settings(
            database_url="postgresql://x/y",
            case_service_url="http://case:1",
            case_service_token=TOKEN,
            user_service_url="http://user:1",
            user_service_token=TOKEN,
        )
    )
    assert isinstance(live.settings_source, OnboardingSettingsClient)
    await live.aclose()


# ------------------------------------------------------------------------------ the lookup sender
class Script:
    """A lookup client: ``"silent"`` never answers, ``"outage"`` cannot, a dict answers."""

    def __init__(self, *steps: str | dict[str, Any]) -> None:
        self.steps = list(steps)
        self.calls = 0

    async def lookup(
        self, system: str, query: Mapping[str, Any], *, tenant_code: str
    ) -> dict[str, Any] | None:
        step = self.steps[min(self.calls, len(self.steps) - 1)]
        self.calls += 1
        if step == "silent":
            await asyncio.sleep(3600)
        if step == "outage":
            raise AdapterError("down")
        assert isinstance(step, dict)
        return step


def lookup_services(
    settings: OnboardingSettings | None,
    client: Script,
    *,
    waits: list[float],
    env_timeout: float = 0.05,
) -> ExecutorServices:
    adapters = AdapterFactory()
    adapters.lookup_timeout_seconds = env_timeout
    adapters.register(LexisNexisLookup, client)
    adapters.register(HibccLookup, client)

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    return ExecutorServices(
        adapters=adapters,
        settings_source=StaticOnboardingSettings(settings) if settings else None,
        sleep=sleep,
    )


def send_ctx(services: ExecutorServices) -> SendContext:
    item = SimpleNamespace(onboarding_case_uid=uuid.uuid4())
    return cast(SendContext, SimpleNamespace(item=item, services=services, session=None))


async def run_lookup(
    services: ExecutorServices, key: str = "lexisnexis.lookup"
) -> tuple[bool, Any]:
    """(skipped, the result) as the sender decides them: the plan, then the timed call."""
    sender = CallAdapterSender(CallAdapterPayload(operation=key))
    ctx = send_ctx(services)
    operation = services.adapters.create(
        key, {"legal_name": "Patel", "address": {"city": "Austin"}}
    )
    plan = await sender._plan(ctx, operation, OperationPolicy())
    if plan is None:
        return True, operation.not_enriched()
    adapter_ctx = AdapterContext(uuid.uuid4(), "OPP_PATEL_1", uuid.uuid4())
    return False, await sender._call_timed(ctx, operation, adapter_ctx, plan, time.monotonic())


def lookups(**by_source: LookupSetting) -> OnboardingSettings:
    base = defaults()
    return base.model_copy(update={"lookups": {**base.lookups, **by_source}})


async def test_without_settings_the_environment_timeout_and_two_tries_apply() -> None:
    client, waits = Script("silent"), []
    skipped, result = await run_lookup(lookup_services(None, client, waits=waits))
    assert not skipped and result.data == {"not_enriched": True}
    assert client.calls == 2 and waits == []


async def test_a_source_has_the_attempts_the_setting_says() -> None:
    client, waits = Script("outage"), []
    setting = LookupSetting(timeout_seconds=1, max_attempts=4, backoff_seconds=0)
    services = lookup_services(lookups(lexisnexis=setting), client, waits=waits)
    _, result = await run_lookup(services)
    assert client.calls == 4 and result.data == {"not_enriched": True}


async def test_the_wait_between_tries_is_slept_between_them_and_not_after_the_last() -> None:
    client, waits = Script("outage"), []
    setting = LookupSetting(timeout_seconds=1, max_attempts=3, backoff_seconds=7)
    services = lookup_services(lookups(lexisnexis=setting), client, waits=waits)
    await run_lookup(services)
    assert client.calls == 3 and waits == [7, 7]


async def test_the_timeout_is_the_one_of_the_source_not_of_the_environment() -> None:
    client, waits = Script("silent"), []
    # the environment would allow 3600 s; the setting is 1 s (the minimum), so the test ends
    services = lookup_services(
        lookups(hibcc=LookupSetting(timeout_seconds=1, max_attempts=1)),
        client,
        waits=waits,
        env_timeout=3600,
    )
    loop = asyncio.get_running_loop()
    started = loop.time()
    _, result = await run_lookup(services, "hibcc.lookup")
    assert result.data == {"not_enriched": True} and loop.time() - started < 5


async def test_an_answer_on_a_later_try_is_an_ordinary_answer() -> None:
    client, waits = Script("outage", {"reference": "abc"}), []
    setting = LookupSetting(timeout_seconds=1, max_attempts=3, backoff_seconds=2)
    _, result = await run_lookup(lookup_services(lookups(lexisnexis=setting), client, waits=waits))
    assert result.outcome == "found" and client.calls == 2 and waits == [2]


async def test_a_switched_off_source_is_skipped_and_not_called() -> None:
    client, waits = Script({"reference": "abc"}), []
    services = lookup_services(lookups(hibcc=LookupSetting(enabled=False)), client, waits=waits)
    skipped, result = await run_lookup(services, "hibcc.lookup")
    assert skipped and result.data == {"not_enriched": True} and client.calls == 0
    # another source is not affected
    assert not (await run_lookup(services, "lexisnexis.lookup"))[0]


async def test_a_setting_longer_than_the_send_budget_is_cut_down_and_says_so() -> None:
    client, waits = Script("outage"), []
    setting = LookupSetting(timeout_seconds=60, max_attempts=5, backoff_seconds=0)
    services = lookup_services(lookups(lexisnexis=setting), client, waits=waits)
    services.send_timeout_seconds = 150  # 2 x 60 = 120 <= 135 < 3 x 60
    with capture_logs() as logs:
        await run_lookup(services)
    assert client.calls == 2
    [clamped] = [e for e in logs if e["event"] == "lookup_setting_clamped"]
    assert clamped["source"] == "lexisnexis" and clamped["limit_seconds"] == 135


# ------------------------------------------------------------------------------ the notice mapping
class Templates:
    """The catalogue (the configurator-service's) holding the given notification template keys."""

    def __init__(self, *keys: str) -> None:
        self.keys = set(keys)

    async def notification_template_uid(self, key: str) -> uuid.UUID | None:
        return uuid.uuid4() if key in self.keys else None


@pytest.fixture
def catalog(monkeypatch: pytest.MonkeyPatch) -> Any:
    def install(*keys: str) -> None:
        monkeypatch.setattr(notice_module, "current_catalog", lambda: Templates(*keys))

    return install


def notice_ctx(settings: OnboardingSettings | None) -> SendContext:
    services = ExecutorServices(
        settings_source=StaticOnboardingSettings(settings) if settings else None
    )
    item = SimpleNamespace(onboarding_case_uid=uuid.uuid4(), tenant_uid=uuid.uuid4())
    return cast(SendContext, SimpleNamespace(item=item, services=services, session=None))


def notice() -> SendNoticeSender:
    return SendNoticeSender(SendNoticePayload(template="welcome", audience="customer"))


async def test_a_notice_goes_with_the_mapped_template(catalog: Any) -> None:
    catalog("welcome_v2")
    mapped = settings_with(notification_mappings={"welcome": "welcome_v2"})
    assert await notice()._template(notice_ctx(mapped)) == "welcome_v2"


async def test_with_no_mapping_or_no_settings_the_key_is_the_workflows() -> None:
    assert await notice()._template(notice_ctx(defaults())) == "welcome"
    assert await notice()._template(notice_ctx(None)) == "welcome"


async def test_a_mapping_to_a_template_that_is_gone_falls_back_and_warns(catalog: Any) -> None:
    catalog()
    mapped = settings_with(notification_mappings={"welcome": "welcome_v2"})
    with capture_logs() as logs:
        assert await notice()._template(notice_ctx(mapped)) == "welcome"
    assert [e["event"] for e in logs] == ["notice_mapping_ignored"]
