"""Settings of the ingest process, from the environment.

Two groups: ``KAFKA_*`` is the connection and is the shared package's (``mckesson_kafka``);
``INGEST_*`` and ``RUNNER_URL`` are what this process does. No database: it reads Kafka and calls
the runner, so it has none of the runner's settings and cannot write to its tables. It refuses to
start with anything missing or unsafe: no key, a short key, an unreadable certificate, clear-text
Kafka outside local, or the runner's key sent over plain http across a network.
"""

from __future__ import annotations

import ipaddress
import math
import os
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from integration_core import OAuthConfig
from mckesson_kafka import KafkaSettings

from app.ingest.processor import SLICE_SECONDS

OAUTH_VENDOR = "ingest_runner"  # the variables are INGEST_RUNNER_OAUTH_*


@dataclass(frozen=True)
class Topics:
    topic: str
    dead_letter_topic: str
    group_id: str


@dataclass(frozen=True)
class IngestSettings:
    kafka: KafkaSettings
    topics: Topics
    runner_url: str
    oauth: OAuthConfig = field(repr=False)
    request_timeout_seconds: float = 10.0
    retry_base_seconds: float = 1.0
    retry_cap_seconds: float = 60.0
    max_conflict_attempts: int = 5
    # a message that is still being retried is reported at ERROR on every Nth attempt
    escalate_every: int = 10
    max_poll_interval_seconds: int = 300
    health_port: int = 8008
    # /health fails if the loop has not shown it is alive for this long (more than one retry slice)
    liveness_seconds: float = 180.0


def _required(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"{name} is required")
    return value


def _number(name: str, default: str, minimum: float) -> float:
    raw = os.environ.get(name, default).strip()
    try:
        value = float(raw)
    except ValueError:
        raise RuntimeError(f"{name} must be a number") from None
    if not math.isfinite(value):
        raise RuntimeError(f"{name} must be a finite number")
    if value < minimum:
        raise RuntimeError(f"{name} must be at least {minimum:g}")
    return value


def _integer(name: str, default: str, minimum: int) -> int:
    value = _number(name, default, minimum)
    if value != int(value):
        raise RuntimeError(f"{name} must be a whole number")
    return int(value)


def runner_url(raw: str, name: str = "RUNNER_URL") -> str:
    """An internal service's address (the runner's by default). A service key goes in a header of
    every call, so plain http is accepted only where the traffic stays on the machine or in the
    cluster: a loopback address, or a service name (no dot, or ``.svc`` / ``.cluster.local``).
    Anything else needs https."""
    parts = urlsplit(raw.strip())
    host = parts.hostname or ""
    if parts.scheme not in ("http", "https") or not host:
        raise RuntimeError(f"{name} must be an http or https URL")
    if parts.scheme == "http" and not _stays_inside(host):
        raise RuntimeError(
            f"{name} must be https unless it is a loopback address or a cluster service name: "
            "the credential travels with every call"
        )
    return raw.strip().rstrip("/")


def _stays_inside(host: str) -> bool:
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        pass
    return "." not in host or host.endswith((".svc", ".cluster.local"))


def get_topics() -> Topics:
    """What is read and where dead letters go: also what the replay tool needs, and nothing more."""
    topic = _required("INGEST_TOPIC")
    group = os.environ.get("INGEST_GROUP_ID", "workflow-runner-ingest").strip()
    if not group:
        raise RuntimeError("INGEST_GROUP_ID must not be empty")
    dead = os.environ.get("INGEST_DEAD_LETTER_TOPIC", "").strip() or f"{topic}.dead-letter"
    if dead == topic:
        raise RuntimeError("INGEST_DEAD_LETTER_TOPIC must not be INGEST_TOPIC")
    return Topics(topic, dead, group)


def _oauth() -> OAuthConfig:
    """The client-credentials settings for the runner (``INGEST_RUNNER_OAUTH_*``): required."""
    try:
        config = OAuthConfig.from_env(OAUTH_VENDOR)
    except ValueError as exc:  # names the variable, never a value
        raise RuntimeError(str(exc)) from None
    if config is None:
        raise RuntimeError(
            "INGEST_RUNNER_OAUTH_TOKEN_URL, INGEST_RUNNER_OAUTH_CLIENT_ID and "
            "INGEST_RUNNER_OAUTH_CLIENT_SECRET are required: the runner is called with an OAuth "
            "2.0 client-credentials token"
        )
    return config


def get_settings() -> IngestSettings:
    oauth = _oauth()
    settings = IngestSettings(
        kafka=KafkaSettings.from_env(),
        topics=get_topics(),
        runner_url=runner_url(_required("RUNNER_URL")),
        oauth=oauth,
        request_timeout_seconds=_number("INGEST_REQUEST_TIMEOUT_SECONDS", "10", 1),
        retry_base_seconds=_number("INGEST_RETRY_BASE_SECONDS", "1", 0.1),
        retry_cap_seconds=_number("INGEST_RETRY_CAP_SECONDS", "60", 1),
        max_conflict_attempts=_integer("INGEST_MAX_CONFLICT_ATTEMPTS", "5", 1),
        escalate_every=_integer("INGEST_ESCALATE_EVERY", "10", 1),
        max_poll_interval_seconds=_integer("INGEST_MAX_POLL_INTERVAL_SECONDS", "300", 30),
        health_port=_integer("INGEST_HEALTH_PORT", "8008", 1),
        liveness_seconds=_number("INGEST_LIVENESS_SECONDS", "180", 30),
    )
    if settings.health_port > 65535:
        raise RuntimeError("INGEST_HEALTH_PORT must be a port number (1 to 65535)")
    # the loop shows it is alive between calls and between wait slices: a call that can last the
    # whole timeout must fit inside the window, or the pod is killed while it waits for the runner
    # (the timeout is per phase: connect, write, read, pool, so one call can take four times it)
    needed = 4 * settings.request_timeout_seconds + SLICE_SECONDS
    if settings.liveness_seconds <= needed:
        raise RuntimeError(
            f"INGEST_LIVENESS_SECONDS must be more than 4 x INGEST_REQUEST_TIMEOUT_SECONDS + "
            f"{SLICE_SECONDS:g} (more than {needed:g})"
        )
    return settings
