"""One message: read it, map it, forward it, then commit it or dead-letter it.

The offset is committed only after the runner answered for the event (accepted, a duplicate it
already had, or a refusal that will not change). So a crash or a stop between the call and the
commit delivers the message again, and the ``dedupe_key`` makes that harmless.

What is retried is decided by the forwarder's verdict (``forwarder.py``). A runner that is down is
waited for without limit, because the message is fine, but the wait is ``source.idle``: the consumer
keeps polling, so a long outage is not a lost group membership. A 409 is tried a few times and then
dead-lettered, because it may never resolve and must not hold the topic for ever. A message that
keeps failing is reported at ERROR every ``escalate_every`` attempts, so a stuck topic is alerted
on.

Broker failures are handled where they happen: a commit that fails is logged and the loop goes on
(the message is redelivered and deduplicated); a dead letter that cannot be written is retried and
never committed past. Nothing is logged from the message body: ids and codes only (ADR-0005).
"""

from __future__ import annotations

import json
import random
from collections.abc import Callable
from dataclasses import dataclass

from mckesson_kafka import MessageSource, RawMessage, SourceError
from mckesson_logging import get_logger
from pydantic import ValidationError

from app.ingest.contract import SourceMessage
from app.ingest.forwarder import Forwarder, Verdict
from app.ingest.health import Health
from app.ingest.mapper import UnmappableMessage, map_message

log = get_logger(__name__)

MAX_EXPONENT = 30  # 2**30 is far past any cap, and a larger one overflows a float
PROCESSING_ERROR = "processing_error"  # the dead-letter reason of a message that broke the reader
SLICE_SECONDS = 5.0  # a wait is cut into slices so the health beat and a stop request are seen


@dataclass(frozen=True)
class RetryPolicy:
    # A 409 gets max_conflict_attempts (up to about 15 s of waiting with these delays, plus the
    # calls). A 404 onboarding_not_found has its own, longer budget: an event can arrive before
    # its onboarding exists (E01 never meets one, an event of a later step can), and a workflow
    # publish takes a while too. 1, 2, 4, 8, 16, 32 s and then 60 s each: a few minutes.
    max_not_found_attempts: int = 8
    base_seconds: float = 1.0
    cap_seconds: float = 60.0
    max_conflict_attempts: int = 5
    # A plain 500 from the runner is a bug it did not expect: one payload that triggers it blocks
    # every message behind it (the partition is read in order and committed after the forward). It
    # gets a bounded budget, then goes to the dead-letter topic as ``runner_500``. A 502, 503 or
    # 504 (the runner or a service behind it is away) is still tried without limit.
    max_server_error_attempts: int = 10
    escalate_every: int = 10
    jitter: float = 0.2  # a delay is up to this fraction shorter, so replicas do not retry together

    def delay(self, attempt: int, rand: Callable[[], float] = random.random) -> float:
        exponent = min(max(attempt - 1, 0), MAX_EXPONENT)
        delay: float = min(self.base_seconds * (2**exponent), self.cap_seconds)
        return delay * (1 - self.jitter * rand())


async def _wait(source: MessageSource, health: Health, seconds: float) -> bool:
    """Wait ``seconds`` in the consumer group, showing the loop is alive. True: stop requested."""
    left = seconds
    while left > 0:
        health.beat()
        step = min(SLICE_SECONDS, left)
        if await source.idle(step):
            return True
        left -= step
    return False


def _coordinates(message: RawMessage) -> dict[str, object]:
    return {"topic": message.topic, "partition": message.partition, "offset": message.offset}


async def _commit(source: MessageSource, message: RawMessage) -> None:
    try:
        await source.commit(message)
    except SourceError as exc:
        # the message is done; if the commit is lost it comes again and the dedupe key absorbs it
        log.error("ingest_commit_failed", reason=exc.reason, **_coordinates(message))


async def _dead_letter(
    source: MessageSource,
    health: Health,
    policy: RetryPolicy,
    message: RawMessage,
    reason: str,
    opportunity_id: str | None = None,
) -> bool:
    """Keep the message in the dead-letter topic, then commit. A dead letter that cannot be written
    is retried until it can: committing past it would lose the message. False: stopped first."""
    attempt = 0
    while True:
        try:
            await source.dead_letter(message, reason)
            break
        except SourceError as exc:
            attempt += 1
            log.error(
                "ingest_dead_letter_failed",
                reason=exc.reason,
                dead_letter_reason=reason,
                attempt=attempt,
                **_coordinates(message),
            )
            if await _wait(source, health, policy.delay(attempt)):
                return False
    # the opportunity (an id) lets on-call find the case from the alert; known once mapped
    extra = {} if opportunity_id is None else {"opportunity_id": opportunity_id}
    log.error("ingest_message_dead_lettered", reason=reason, **extra, **_coordinates(message))
    await _commit(source, message)
    return True


def _parse(raw: bytes) -> SourceMessage | str:
    """The wrapper, or why it is not one (names of fields and a kind, never a value)."""
    try:
        return SourceMessage.model_validate(json.loads(raw))
    except ValidationError as exc:
        fields = sorted({".".join(str(p) for p in e["loc"]) for e in exc.errors()})
        return "wrapper_invalid: " + ", ".join(fields)
    except ValueError:
        return "not_json"
    except Exception as exc:  # a message that breaks the reader is dead-lettered
        # e.g. RecursionError from deeply nested JSON: the same bytes would break every restart
        log.error("ingest_message_unprocessable", stage="parse", error_type=type(exc).__name__)
        return PROCESSING_ERROR


async def process(
    message: RawMessage,
    source: MessageSource,
    forwarder: Forwarder,
    policy: RetryPolicy,
    health: Health,
) -> None:
    """Handle one message to the end. Returns without committing only when stopped mid-retry."""
    where = _coordinates(message)
    log.info("ingest_message_received", **where)
    parsed = _parse(message.value)
    if isinstance(parsed, str):
        log.warning("ingest_message_unreadable", detail=parsed, **where)
        reason = PROCESSING_ERROR if parsed == PROCESSING_ERROR else "invalid_message"
        await _dead_letter(source, health, policy, message, reason)
        return
    context: dict[str, object] = dict(where)  # the opportunity is added once the message is mapped
    try:
        event = map_message(parsed)
    except UnmappableMessage as exc:
        log.warning(
            "ingest_message_unmappable",
            reason=exc.code,
            event_type=parsed.type,
            fields=exc.detail,
            **context,
        )
        await _dead_letter(source, health, policy, message, exc.code)
        return
    except Exception as exc:  # a mapper bug on one message must not stop the topic
        # without this, one message the mapper cannot handle crashes the process, which restarts,
        # reads the same uncommitted message and crashes again: the whole topic is blocked
        log.error(
            "ingest_message_unprocessable",
            stage="map",
            error_type=type(exc).__name__,
            event_type=parsed.type,
            **context,
        )
        await _dead_letter(source, health, policy, message, PROCESSING_ERROR)
        return

    context["opportunity_id"] = event.subject.ident  # an id, not personal data (ADR-0005)
    # One counter for each way of being turned away, so that a long run of one never spends the
    # budget of another: 409 (conflicts), 404 (not_found_attempts), plain 500 (server_errors) and
    # 502/503/504 (unavailable, which has no limit).
    conflicts = unavailable = server_errors = not_found_attempts = 0
    while True:
        health.beat()
        outcome = await forwarder.forward(event, **context)
        if outcome.verdict is Verdict.DELIVERED:
            await _commit(source, message)
            return
        if outcome.verdict is Verdict.PERMANENT:
            reason = f"runner_{outcome.status}" + (f"_{outcome.code}" if outcome.code else "")
            await _dead_letter(source, health, policy, message, reason, event.subject.ident)
            return
        if outcome.verdict is Verdict.RETRY_CONFLICT:
            not_found = outcome.status == 404
            if not_found:
                not_found_attempts += 1
            else:
                conflicts += 1
            limit = policy.max_not_found_attempts if not_found else policy.max_conflict_attempts
            if (not_found_attempts if not_found else conflicts) >= limit:
                reason = f"retries_exhausted_{outcome.code or outcome.status}"
                await _dead_letter(source, health, policy, message, reason, event.subject.ident)
                return
            attempt = not_found_attempts if not_found else conflicts
        else:
            if outcome.status == 500:
                server_errors += 1
                attempt = server_errors
            else:
                unavailable += 1
                attempt = unavailable
            if outcome.status == 500 and attempt >= policy.max_server_error_attempts:
                log.error(
                    "ingest_message_runner_500_exhausted",
                    event_type=event.event_type,
                    attempts=attempt,
                    **context,
                )
                await _dead_letter(
                    source, health, policy, message, "runner_500", event.subject.ident
                )
                return
        stuck = attempt % policy.escalate_every == 0
        (log.error if stuck else log.warning)(
            "ingest_message_stuck" if stuck else "ingest_retry_scheduled",
            event_type=event.event_type,
            verdict=outcome.verdict.value,
            status=outcome.status,
            code=outcome.code,
            attempt=attempt,
            **context,
        )
        if await _wait(source, health, policy.delay(attempt)):
            return  # stopping: leave it uncommitted, it is delivered again


async def run(
    source: MessageSource, forwarder: Forwarder, policy: RetryPolicy, health: Health
) -> None:
    """Read until a stop is requested; the source is closed once, after the last message."""
    await source.start()
    health.mark_started()
    log.info("ingest_started")
    try:
        async for message in source.messages():
            health.beat()
            if message is not None:
                await process(message, source, forwarder, policy, health)
    finally:
        await source.stop()
        log.info("ingest_stopped")
