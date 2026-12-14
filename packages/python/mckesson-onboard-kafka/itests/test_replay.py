"""Replaying dead letters against a real broker."""

from __future__ import annotations

import pytest

from itests.conftest import read_all
from mckesson_kafka import KafkaPublisher, KafkaSettings, replay

pytestmark = pytest.mark.integration


async def seed_dead_letters(settings: KafkaSettings, topic: str) -> None:
    publisher = KafkaPublisher(settings)
    await publisher.start()
    try:
        for body, reason in (
            (b"one", "invalid_data"),
            (b"two", "unsupported_type"),
            (b"three", "invalid_data"),
        ):
            await publisher.publish(
                topic, body, key=b"k", headers=[("dead_letter_reason", reason.encode())]
            )
    finally:
        await publisher.stop()


async def test_a_dry_run_counts_and_publishes_nothing(
    settings: KafkaSettings, topics: tuple[str, str]
) -> None:
    source, dead = topics
    await seed_dead_letters(settings, dead)
    result = await replay(settings, dead_letter_topic=dead, target_topic=source, dry_run=True)
    assert (result.read, result.replayed) == (3, 3)
    assert await read_all(settings, source, 1) == []


async def test_replay_copies_the_body_and_key_to_the_target_topic(
    settings: KafkaSettings, topics: tuple[str, str]
) -> None:
    source, dead = topics
    await seed_dead_letters(settings, dead)
    result = await replay(settings, dead_letter_topic=dead, target_topic=source, dry_run=False)
    assert (result.read, result.replayed, result.skipped) == (3, 3, 0)
    copied = await read_all(settings, source, 3)
    assert [m.value for m in copied] == [b"one", b"two", b"three"]
    assert all(m.key == b"k" and m.headers["replayed_from"] == dead.encode() for m in copied)


async def test_replay_can_pick_one_reason_and_a_limit(
    settings: KafkaSettings, topics: tuple[str, str]
) -> None:
    source, dead = topics
    await seed_dead_letters(settings, dead)
    result = await replay(
        settings,
        dead_letter_topic=dead,
        target_topic=source,
        reason="invalid_data",
        limit=1,
        dry_run=False,
    )
    assert (result.read, result.replayed, result.skipped) == (3, 1, 2)
    assert [m.value for m in await read_all(settings, source, 1)] == [b"one"]


async def test_an_empty_or_missing_dead_letter_topic_is_not_an_error(
    settings: KafkaSettings, topics: tuple[str, str]
) -> None:
    source, dead = topics
    result = await replay(settings, dead_letter_topic=dead, target_topic=source, dry_run=False)
    assert (result.read, result.replayed) == (0, 0)
