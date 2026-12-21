"""``python -m app.ingest``: read the topic and forward each message to the runner.

On SIGINT or SIGTERM it asks the source to stop: the message in hand is finished (or, if it is
being retried, left uncommitted and delivered again on the next start), then the Kafka clients are
closed once and the process exits 0. A failure the process cannot work around (the broker cannot
be reached at start, a poll fails) is logged and exits 1, so the orchestrator restarts it. A
setting that is missing or unsafe is logged with what is wrong (the message names variables, never
values) and exits 2: restarting will not help, someone has to change the configuration.
"""

from __future__ import annotations

import asyncio
import contextlib
import signal
import ssl
import sys

import httpx
from integration_core import OAuthClientCredentials
from mckesson_kafka import KafkaSource, MessageSource
from mckesson_logging import configure_logging, get_logger

from app.ingest.forwarder import Forwarder
from app.ingest.health import Health, serve
from app.ingest.processor import RetryPolicy, run
from app.ingest.settings import OAUTH_VENDOR, IngestSettings, get_settings

configure_logging()
log = get_logger(__name__)


def _on_signals(source: MessageSource) -> None:
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, source.request_stop)
        except NotImplementedError:  # Windows: no loop signal handlers
            signal.signal(sig, lambda *_: loop.call_soon_threadsafe(source.request_stop))


async def main(settings: IngestSettings) -> None:
    source = KafkaSource(
        settings.kafka,
        topic=settings.topics.topic,
        group_id=settings.topics.group_id,
        dead_letter_topic=settings.topics.dead_letter_topic,
        max_poll_interval_ms=settings.max_poll_interval_seconds * 1000,
    )
    _on_signals(source)
    health = Health(settings.liveness_seconds)
    server = await serve(health, settings.health_port)
    policy = RetryPolicy(
        base_seconds=settings.retry_base_seconds,
        cap_seconds=settings.retry_cap_seconds,
        max_conflict_attempts=settings.max_conflict_attempts,
        escalate_every=settings.escalate_every,
    )
    try:
        # redirects are never followed: the access token must not travel where a redirect points
        async with httpx.AsyncClient(
            base_url=settings.runner_url,
            timeout=settings.request_timeout_seconds,
            follow_redirects=False,
        ) as client:
            auth = OAuthClientCredentials(settings.oauth, client, adapter=OAUTH_VENDOR)
            await run(source, Forwarder(client, auth), policy, health)
    finally:
        server.close()
        with contextlib.suppress(Exception):
            await server.wait_closed()


if __name__ == "__main__":
    try:
        configuration = get_settings()
        # the TLS files are read here, so an unreadable or wrong certificate is a configuration
        # error (exit 2) and not a crash that is restarted for ever
        configuration.kafka.client_options()
    except (RuntimeError, OSError, ssl.SSLError) as exc:
        # no exception info: the text names variables and files, and a traceback adds nothing
        log.error("ingest_configuration_invalid", problem=str(exc))
        sys.exit(2)
    try:
        asyncio.run(main(configuration))
    except KeyboardInterrupt:
        pass  # a Ctrl-C that came before the handlers were installed
    except Exception as exc:  # the one place that exits: say why, then let the orchestrator restart
        # a traceback is safe: no message body is ever put in an exception
        log.error("ingest_crashed", error_type=type(exc).__name__, exc_info=True)
        sys.exit(1)
