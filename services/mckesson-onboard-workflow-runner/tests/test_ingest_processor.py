"""The processor against a scripted source and a fake runner: what is committed, retried or kept."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from app.ingest import forwarder as forwarder_module
from app.ingest import processor as processor_module
from app.ingest.forwarder import Forwarder
from app.ingest.health import Health
from app.ingest.processor import RetryPolicy, process, run
from testing.ingest_fakes import FakeAuth, FakeSource
from testing.ingest_helpers import DEDUPE_KEY, raw, start_message
from testing.ingest_runner import Runner, error

FAST = RetryPolicy(
    base_seconds=0.001,
    cap_seconds=0.002,
    max_conflict_attempts=3,
    max_not_found_attempts=5,
    max_server_error_attempts=4,
    escalate_every=2,
)


def forwarder(runner: Callable[[httpx.Request], httpx.Response]) -> Forwarder:
    client = httpx.AsyncClient(transport=httpx.MockTransport(runner), base_url="http://runner")
    return Forwarder(client, FakeAuth())


def health() -> Health:
    return Health(liveness_seconds=60)


async def handle(source: FakeSource, runner: Runner, policy: RetryPolicy = FAST) -> Health:
    h = health()
    await run(source, forwarder(runner), policy, h)
    return h


class Recorder:
    """Stands in for a module's logger: records every call so a test can read what was logged."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    def __getattr__(self, level: str) -> Callable[..., None]:
        def record(event: str, **fields: Any) -> None:
            self.calls.append((level, event, fields))

        return record

    def events(self, level: str | None = None) -> list[str]:
        return [e for lv, e, _ in self.calls if level in (None, lv)]


@pytest.fixture
def logs(monkeypatch: pytest.MonkeyPatch) -> Recorder:
    recorder = Recorder()
    monkeypatch.setattr(processor_module, "log", recorder)
    monkeypatch.setattr(forwarder_module, "log", recorder)
    return recorder


# ------------------------------------------------------------------ delivered
async def test_a_start_message_is_posted_with_the_key_and_committed() -> None:
    source, runner = FakeSource([raw(start_message())]), Runner()
    h = await handle(source, runner)
    request = runner.requests[0]
    assert request.url.path == "/events" and request.headers["authorization"] == "Bearer token-1"
    assert request.headers["x-request-id"].startswith("ingest-")
    body = json.loads(request.content)
    assert body["event_type"] == "salesforce.opportunity.secure_voc"
    assert body["dedupe_key"] == DEDUPE_KEY
    assert len(source.committed) == 1 and source.dead_lettered == []
    assert (source.starts, source.stops) == (1, 1), "opened once, closed once"
    assert h.ready


async def test_the_same_message_twice_is_one_accepted_event() -> None:
    source = FakeSource([raw(start_message(), 0), raw(start_message(), 1)])
    runner = Runner()
    await handle(source, runner)
    assert {json.loads(r.content)["dedupe_key"] for r in runner.requests} == {DEDUPE_KEY}
    assert len(source.committed) == 2 and source.dead_lettered == []  # 202, then 200: both done


async def test_messages_with_other_ids_for_one_opportunity_are_one_event() -> None:
    source = FakeSource(
        [raw(start_message("a"), 0), raw(start_message("b"), 1), raw(start_message(), 2)]
    )
    runner = Runner()
    await handle(source, runner)
    assert {json.loads(r.content)["dedupe_key"] for r in runner.requests} == {DEDUPE_KEY}
    assert len(source.committed) == 3 and source.dead_lettered == []


# ------------------------------------------------------------------ messages that can never work
@pytest.mark.parametrize("payload", [b"not json", b"{}", b'{"id": "1"}'])
async def test_a_message_that_is_not_ours_is_dead_lettered(payload: bytes) -> None:
    source, runner = FakeSource([raw(payload)]), Runner()
    await handle(source, runner)
    assert runner.requests == []
    assert [reason for _, reason in source.dead_lettered] == ["invalid_message"]
    assert len(source.committed) == 1, "committed too: it would never improve"


async def test_json_nested_too_deep_to_read_is_dead_lettered_not_a_crash_loop() -> None:
    """RecursionError is neither a ValueError nor a validation error. Unhandled, it would end the
    process, which restarts, reads the same uncommitted message and ends again: the whole topic
    blocked by one message."""
    source, runner = FakeSource([raw(b"[" * 200_000)]), Runner()
    await handle(source, runner)
    assert runner.requests == []
    assert [reason for _, reason in source.dead_lettered] == ["processing_error"]
    assert len(source.committed) == 1


async def test_a_message_the_mapper_cannot_handle_is_dead_lettered_not_a_crash_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(_: object) -> None:
        raise TypeError("a bug in a future mapper")

    monkeypatch.setattr(processor_module, "map_message", broken)
    source, runner = FakeSource([raw(start_message()), raw(start_message("evt-2"), 1)]), Runner()
    await handle(source, runner)
    assert runner.requests == []
    assert [reason for _, reason in source.dead_lettered] == ["processing_error"] * 2
    assert len(source.committed) == 2, "the topic keeps moving"


async def test_a_message_with_bad_data_is_dead_lettered_without_calling_the_runner() -> None:
    data = start_message()["data"]
    del data["account_name"]
    source, runner = FakeSource([raw({**start_message(), "data": data})]), Runner()
    await handle(source, runner)
    assert runner.requests == []
    assert [reason for _, reason in source.dead_lettered] == ["invalid_data"]


async def test_an_event_the_runner_refuses_is_dead_lettered_with_its_code() -> None:
    source, runner = FakeSource([raw(start_message())]), Runner(error(422, "unknown_event_type"))
    await handle(source, runner)
    assert [reason for _, reason in source.dead_lettered] == ["runner_422_unknown_event_type"]
    assert len(source.committed) == 1


# ------------------------------------------------------------------ not the message's fault
@pytest.mark.parametrize(
    "failure",
    [
        httpx.ConnectError("down"),
        error(503),
        error(500, "unhandled"),
        error(403, "service_not_allowed"),
        error(404),  # a wrong URL
        error(404, "route_missing"),
        error(405),
        error(408),
        error(429),
        httpx.Response(301, headers={"location": "http://elsewhere/events"}),
    ],
)
async def test_what_is_not_about_the_message_is_retried_and_never_dead_lettered(
    failure: httpx.Response | Exception,
) -> None:
    source, runner = FakeSource([raw(start_message())]), Runner(failure, failure)
    await handle(source, runner)
    assert len(runner.requests) == 3 and len(source.idles) == 2
    assert len(source.committed) == 1 and source.dead_lettered == []


async def test_a_conflict_is_retried_then_succeeds() -> None:
    source, runner = FakeSource([raw(start_message())]), Runner(error(409, "no_workflow"))
    await handle(source, runner)
    assert len(runner.requests) == 2 and source.dead_lettered == []


async def test_a_conflict_that_does_not_resolve_is_dead_lettered_after_the_limit() -> None:
    source = FakeSource([raw(start_message())])
    runner = Runner(*[error(409, "no_workflow")] * 10)
    await handle(source, runner)
    assert len(runner.requests) == FAST.max_conflict_attempts
    assert [reason for _, reason in source.dead_lettered] == ["retries_exhausted_no_workflow"]
    assert len(source.committed) == 1


async def test_a_plain_500_is_retried_a_bounded_number_of_times_then_dead_lettered() -> None:
    """One payload that makes the runner fail with a 500 every time must not block the partition
    for ever (PR 92 review, item 10)."""
    source = FakeSource([raw(start_message())])
    runner = Runner(*[error(500, "unhandled")] * 20)
    await handle(source, runner)
    assert len(runner.requests) == FAST.max_server_error_attempts
    assert [reason for _, reason in source.dead_lettered] == ["runner_500"]
    assert len(source.committed) == 1


async def test_a_503_is_never_given_up_on() -> None:
    """The runner or a service behind it is away: waiting is right, dead-lettering is not."""
    source = FakeSource([raw(start_message())], stop_on_idle=12)
    runner = Runner(*[error(503)] * 30)
    await handle(source, runner)
    assert len(runner.requests) > FAST.max_server_error_attempts
    assert source.dead_lettered == [] and source.committed == []


async def test_an_onboarding_that_is_not_there_yet_is_a_bounded_retry_too() -> None:
    source = FakeSource([raw(start_message())])
    runner = Runner(*[error(404, "onboarding_not_found")] * 10)
    await handle(source, runner)
    assert len(runner.requests) == FAST.max_not_found_attempts > FAST.max_conflict_attempts
    assert [reason for _, reason in source.dead_lettered] == [
        "retries_exhausted_onboarding_not_found"
    ]


async def test_the_retries_of_one_kind_do_not_spend_the_budget_of_another() -> None:
    """Each way of being turned away has its own count (PR 92 review): a long run of 503s must not
    make the first 500 the last, and retried 404s must not make the first 409 the last."""
    enough = FAST.max_server_error_attempts + 2
    source = FakeSource([raw(start_message())])
    runner = Runner(*[error(503)] * enough, error(500, "unhandled"))
    await handle(source, runner)
    assert source.dead_lettered == [], "503s did not count against the plain-500 limit"

    source = FakeSource([raw(start_message())])
    runner = Runner(
        *[error(404, "onboarding_not_found")] * (FAST.max_conflict_attempts + 1),
        error(409, "no_workflow"),
    )
    await handle(source, runner)
    assert source.dead_lettered == [], "404s did not count against the 409 limit"


async def test_a_stop_during_a_retry_leaves_the_message_uncommitted() -> None:
    source = FakeSource([raw(start_message())], stop_on_idle=1)
    runner = Runner(*[error(503)] * 100)
    await handle(source, runner)
    assert source.committed == [] and source.dead_lettered == []
    assert (source.starts, source.stops) == (1, 1)


# ------------------------------------------------------------------ the broker fails
async def test_a_failed_commit_is_logged_and_the_next_message_is_still_processed(
    logs: Recorder,
) -> None:
    source = FakeSource([raw(start_message("a"), 0), raw(start_message("b"), 1)], commit_errors=1)
    await handle(source, Runner())
    assert [m.offset for m in source.committed] == [1], "the first commit was lost"
    assert "ingest_commit_failed" in logs.events("error")


async def test_a_dead_letter_that_cannot_be_written_is_retried_and_never_committed_past() -> None:
    source = FakeSource([raw(b"not json")], dead_letter_errors=2)
    await handle(source, Runner())
    assert len(source.idles) == 2, "waited, and tried again, twice"
    assert [r for _, r in source.dead_lettered] == ["invalid_message"]
    assert len(source.committed) == 1


async def test_a_stop_while_a_dead_letter_cannot_be_written_commits_nothing() -> None:
    source = FakeSource([raw(b"not json")], dead_letter_errors=100, stop_on_idle=2)
    await handle(source, Runner())
    assert source.committed == [] and source.dead_lettered == []


# ------------------------------------------------------------------ alerting and logging
async def test_a_message_that_keeps_failing_is_reported_at_error_every_nth_attempt(
    logs: Recorder,
) -> None:
    source = FakeSource([raw(start_message())], stop_on_idle=5)
    await handle(source, Runner(*[error(503)] * 100))  # escalate_every=2: attempts 2 and 4
    assert logs.events("error").count("ingest_message_stuck") == 2
    assert logs.events("warning").count("ingest_retry_scheduled") == 3


async def test_no_log_line_carries_a_value_from_the_message(logs: Recorder) -> None:
    messages = [
        raw(start_message("a"), 0),
        raw(b"Patel dr.patel@example.invalid", 1),
        raw({**start_message("b"), "data": {"contact": {"email": "dr.patel@example.invalid"}}}, 2),
    ]
    await handle(FakeSource(messages), Runner(error(503)))
    text = json.dumps([c[2] for c in logs.calls], default=str)
    for value in ("Patel", "dr.patel", "example.invalid", "100 Main"):
        assert value not in text
    assert "006-4411" in text, "the opportunity id is logged: an id, not personal data"


# ------------------------------------------------------------------ the retry delay
def test_the_retry_delay_doubles_up_to_the_cap() -> None:
    policy = RetryPolicy(base_seconds=1, cap_seconds=10, jitter=0)
    assert [policy.delay(n) for n in (1, 2, 3, 4, 5)] == [1, 2, 4, 8, 10]


@pytest.mark.parametrize("attempt", [1025, 2000, 10**9])
def test_the_delay_never_overflows_however_long_the_outage(attempt: int) -> None:
    assert RetryPolicy(base_seconds=1, cap_seconds=60, jitter=0).delay(attempt) == 60


def test_jitter_only_shortens_the_delay_and_by_at_most_its_fraction() -> None:
    policy = RetryPolicy(base_seconds=10, cap_seconds=10, jitter=0.2)
    assert policy.delay(1, rand=lambda: 0.0) == 10
    assert policy.delay(1, rand=lambda: 1.0) == pytest.approx(8.0)


async def test_process_alone_commits_after_the_runner_answers() -> None:
    source = FakeSource()
    await process(raw(start_message()), source, forwarder(Runner()), FAST, health())
    assert len(source.committed) == 1


def test_a_second_event_type_needs_a_decision_on_how_long_it_may_arrive_early() -> None:
    """Only E01 is mapped, and E01 creates its onboarding, so it never meets a 404. The 404 budget
    (``max_not_found_attempts``) was sized for that. When another type is mapped, decide whether an
    event of it can arrive minutes before its onboarding, size the budget, then update this test
    (PR 92 review, item 11)."""
    from app.ingest.mapper import supported_types

    assert supported_types() == {"salesforce.opportunity.secure_voc"}


async def test_a_refused_token_is_retried_never_dead_lettered() -> None:
    """A 401 is answered once with a new token (two calls in one attempt); if the runner still
    refuses, the message waits and is tried again later."""
    failure = error(401, "unauthorized")
    source, runner = FakeSource([raw(start_message())]), Runner(failure, failure, failure, failure)
    await handle(source, runner)
    assert len(runner.requests) == 5 and len(source.idles) == 2
    assert len(source.committed) == 1 and source.dead_lettered == []
