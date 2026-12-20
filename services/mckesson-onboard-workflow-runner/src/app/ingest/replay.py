"""``python -m app.ingest.replay``: copy dead letters back to the source topic, on purpose.

After the cause is fixed (a mapper, a seeded workflow) replay the messages that were set aside.
Without ``--yes`` it only counts. The ingest's dedupe key keeps a message that was already handled
from being handled twice. See ``mckesson_kafka.replay``.

    python -m app.ingest.replay                       # how many dead letters, nothing published
    python -m app.ingest.replay --reason runner_422_unknown_event_type --yes
    python -m app.ingest.replay --limit 10 --yes
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from mckesson_kafka import KafkaSettings, SourceError, replay
from mckesson_logging import configure_logging, get_logger

from app.ingest.settings import get_topics

log = get_logger(__name__)


async def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.ingest.replay", description=__doc__)
    parser.add_argument("--reason", help="only dead letters with this dead_letter_reason")
    parser.add_argument("--limit", type=int, help="replay at most this many")
    parser.add_argument("--yes", action="store_true", help="publish them (without it: count only)")
    args = parser.parse_args(argv)
    try:
        topics = get_topics()
        kafka = KafkaSettings.from_env()
    except RuntimeError as exc:
        # no exception info: the text names variables, and a traceback adds nothing
        log.error("replay_configuration_invalid", problem=str(exc))
        return 2
    try:
        result = await replay(
            kafka,
            dead_letter_topic=topics.dead_letter_topic,
            target_topic=topics.topic,
            reason=args.reason,
            limit=args.limit,
            dry_run=not args.yes,
        )
    except SourceError as exc:
        log.error("replay_failed", error_type=type(exc).__name__)
        return 1
    verb = "replayed" if args.yes else "would replay"
    log.info(
        "replay_finished",
        read=result.read,
        replayed=result.replayed,
        skipped=result.skipped,
        dry_run=not args.yes,
    )
    sys.stdout.write(f"read {result.read}, {verb} {result.replayed}, skipped {result.skipped}\n")
    return 0


if __name__ == "__main__":
    configure_logging()
    sys.exit(asyncio.run(main(sys.argv[1:])))
