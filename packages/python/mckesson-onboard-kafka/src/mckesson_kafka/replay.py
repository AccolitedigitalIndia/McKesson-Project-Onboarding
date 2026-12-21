"""Copy dead letters back to a topic, on purpose.

A dead letter is a message that could not be processed. After the cause is fixed (a mapper, a
missing workflow, a config row) a person replays them. This reads the dead-letter topic from the
start up to where it ends *now* (so a message that fails again and is dead-lettered again is not
read in a loop) and publishes each to ``target_topic``, with the original key and body and a
``replayed_from`` header. It joins no consumer group and commits nothing, so it can be run again;
the service's dedupe key keeps a message that was already handled from being handled twice.

The dead-letter topic holds the same data as the source topic, unredacted, because a replay needs
it: give it the same access control and a retention of days, not months.
"""

from __future__ import annotations

from dataclasses import dataclass

from aiokafka import AIOKafkaConsumer, TopicPartition
from aiokafka.admin import AIOKafkaAdminClient
from aiokafka.errors import KafkaError
from mckesson_logging import get_logger

from mckesson_kafka.errors import SourceError
from mckesson_kafka.publisher import KafkaPublisher
from mckesson_kafka.settings import KafkaSettings

log = get_logger(__name__)

# consecutive polls (one second each) that return nothing before the replay stops waiting for the
# end of a partition that does not seem to have more to give
MAX_EMPTY_POLLS = 15


@dataclass(frozen=True)
class ReplayResult:
    read: int
    replayed: int
    skipped: int


async def _partitions(settings: KafkaSettings, topic: str) -> list[TopicPartition]:
    """The partitions of a topic, from the admin API (a consumer that has not subscribed to a topic
    does not know it). A topic that does not exist has none."""
    admin = AIOKafkaAdminClient(**settings.client_options())
    await admin.start()
    try:
        (description,) = await admin.describe_topics([topic])
    finally:
        await admin.close()
    if description.get("error_code"):
        return []
    return [TopicPartition(topic, p["partition"]) for p in description["partitions"]]


async def replay(
    settings: KafkaSettings,
    *,
    dead_letter_topic: str,
    target_topic: str,
    reason: str | None = None,
    limit: int | None = None,
    dry_run: bool = True,
) -> ReplayResult:
    """``reason``: only the dead letters with this ``dead_letter_reason``. ``limit``: at most this
    many are replayed. ``dry_run`` (the default): count, publish nothing."""
    consumer = AIOKafkaConsumer(
        group_id=None, enable_auto_commit=False, **settings.client_options()
    )
    publisher = KafkaPublisher(settings)
    read = replayed = skipped = 0
    empty_polls = 0
    try:
        await consumer.start()
        if not dry_run:
            await publisher.start()
        partitions = await _partitions(settings, dead_letter_topic)
        if not partitions:
            return ReplayResult(0, 0, 0)
        consumer.assign(partitions)
        await consumer.seek_to_beginning(*partitions)
        ends = await consumer.end_offsets(partitions)
        while any([await consumer.position(p) < ends[p] for p in partitions]):
            batches = await consumer.getmany(timeout_ms=1000)
            if not any(batches.values()):
                # a partition whose position never reaches its end offset (compacted away, or
                # a transaction marker at the tail) would loop here for ever
                empty_polls += 1
                if empty_polls >= MAX_EMPTY_POLLS:
                    log.warning(
                        "dead_letter_replay_ended_early",
                        dead_letter_topic=dead_letter_topic,
                        empty_polls=empty_polls,
                    )
                    break
                continue
            empty_polls = 0
            for batch in batches.values():
                for record in batch:
                    if record.offset >= ends[TopicPartition(record.topic, record.partition)]:
                        continue  # written after the replay began
                    read += 1
                    headers = dict(record.headers or [])
                    if reason is not None and headers.get("dead_letter_reason") != reason.encode():
                        skipped += 1
                        continue
                    if limit is not None and replayed >= limit:
                        skipped += 1
                        continue
                    replayed += 1
                    if not dry_run:
                        await publisher.publish(
                            target_topic,
                            record.value or b"",
                            key=record.key,
                            headers=[("replayed_from", dead_letter_topic.encode())],
                        )
    except KafkaError as exc:
        raise SourceError("replay", type(exc).__name__) from None
    finally:
        await publisher.stop()
        await consumer.stop()
    log.info(
        "dead_letters_replayed",
        dead_letter_topic=dead_letter_topic,
        target_topic=target_topic,
        read=read,
        replayed=replayed,
        skipped=skipped,
        dry_run=dry_run,
    )
    return ReplayResult(read, replayed, skipped)
