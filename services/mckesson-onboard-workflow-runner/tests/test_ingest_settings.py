"""Settings of the ingest process: it refuses to start without what it needs or unsafe."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from app.ingest.settings import get_settings, get_topics, runner_url

GOOD = {
    "ENVIRONMENT": "local",
    "RUNNER_URL": "http://localhost:8004/",
    "INGEST_RUNNER_OAUTH_TOKEN_URL": "https://idp.example/oauth2/token",
    "INGEST_RUNNER_OAUTH_CLIENT_ID": "ingest",
    "INGEST_RUNNER_OAUTH_CLIENT_SECRET": "s" * 24,
    "INGEST_RUNNER_OAUTH_SCOPE": "runner.events",
    "KAFKA_BOOTSTRAP_SERVERS": "broker:9092",
    "INGEST_TOPIC": "salesforce.opportunity",
}
OTHER = (
    "KAFKA_SECURITY_PROTOCOL",
    "INGEST_DEAD_LETTER_TOPIC",
    "INGEST_GROUP_ID",
    "INGEST_HEALTH_PORT",
)


def env(monkeypatch: pytest.MonkeyPatch, **values: str) -> None:
    for name in (*GOOD, *OTHER):
        monkeypatch.delenv(name, raising=False)
    for name, value in {**GOOD, **values}.items():
        monkeypatch.setenv(name, value)


def test_the_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    env(monkeypatch)
    settings = get_settings()
    assert settings.runner_url == "http://localhost:8004"
    assert settings.topics.dead_letter_topic == "salesforce.opportunity.dead-letter"
    assert settings.topics.group_id == "workflow-runner-ingest"
    assert settings.health_port == 8008


@pytest.mark.parametrize(
    "missing",
    ["RUNNER_URL", "INGEST_RUNNER_OAUTH_TOKEN_URL", "KAFKA_BOOTSTRAP_SERVERS", "INGEST_TOPIC"],
)
def test_it_refuses_to_start_without_what_it_needs(
    monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    env(monkeypatch)
    monkeypatch.delenv(missing)
    with pytest.raises(RuntimeError, match=missing):
        get_settings()


def test_a_client_id_without_a_secret_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    env(monkeypatch)
    monkeypatch.delenv("INGEST_RUNNER_OAUTH_CLIENT_SECRET")
    with pytest.raises(RuntimeError, match="INGEST_RUNNER_OAUTH_CLIENT_SECRET"):
        get_settings()


def test_the_token_url_must_be_https_and_the_secret_is_not_in_the_repr(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env(monkeypatch, INGEST_RUNNER_OAUTH_TOKEN_URL="http://idp.example/token")
    with pytest.raises(RuntimeError, match="https"):
        get_settings()
    env(monkeypatch)
    settings = get_settings()
    assert settings.oauth.scope == "runner.events"
    assert "s" * 24 not in repr(settings)


def test_clear_text_kafka_is_refused_outside_local(monkeypatch: pytest.MonkeyPatch) -> None:
    env(monkeypatch, ENVIRONMENT="dev")
    with pytest.raises(RuntimeError, match="clear text"):
        get_settings()


def test_the_dead_letter_topic_must_differ_and_the_group_must_not_be_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    env(monkeypatch, INGEST_DEAD_LETTER_TOPIC="salesforce.opportunity")
    with pytest.raises(RuntimeError, match="INGEST_DEAD_LETTER_TOPIC"):
        get_topics()
    env(monkeypatch, INGEST_GROUP_ID=" ")
    with pytest.raises(RuntimeError, match="INGEST_GROUP_ID"):
        get_topics()


def test_the_secrets_are_not_in_the_repr(monkeypatch: pytest.MonkeyPatch) -> None:
    env(monkeypatch)
    assert "t" * 24 not in repr(get_settings())


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:8004",
        "http://127.0.0.1:8004",
        "http://[::1]:8004",
        "http://workflow-runner:8004",
        "http://workflow-runner.bounteous-mack-onboard-dev.svc:8004",
        "http://workflow-runner.dev.svc.cluster.local:8004",
        "https://runner.example.com",
    ],
)
def test_the_runner_url_may_be_plain_http_only_where_traffic_stays_inside(url: str) -> None:
    assert runner_url(url) == url


@pytest.mark.parametrize(
    "url", ["http://runner.example.com", "http://10.0.0.5:8004", "ftp://runner", "runner:8004", ""]
)
def test_any_other_runner_url_is_refused(url: str) -> None:
    with pytest.raises(RuntimeError, match="RUNNER_URL"):
        runner_url(url)


def test_the_process_says_what_is_wrong_and_exits_2_without_starting() -> None:
    """A bad setting is not a crash to restart: it exits 2 and the log line names the variable."""
    service = Path(__file__).resolve().parents[1]
    env = {
        **os.environ,
        "PYTHONPATH": str(service / "src"),
        "ENVIRONMENT": "dev",  # not local: clear-text Kafka is refused
        "KAFKA_BOOTSTRAP_SERVERS": "broker:9092",
        "INGEST_TOPIC": "t",
        "RUNNER_URL": "http://workflow-runner:8004",
        "INGEST_RUNNER_OAUTH_TOKEN_URL": "https://idp.example/oauth2/token",
        "INGEST_RUNNER_OAUTH_CLIENT_ID": "ingest",
        "INGEST_RUNNER_OAUTH_CLIENT_SECRET": "x" * 24,
    }
    done = subprocess.run(
        [sys.executable, "-m", "app.ingest"], env=env, capture_output=True, text=True, timeout=60
    )
    output = done.stdout + done.stderr
    assert done.returncode == 2
    assert "ingest_configuration_invalid" in output and "KAFKA_SECURITY_PROTOCOL" in output
    assert "x" * 24 not in output


def test_the_liveness_window_must_outlast_a_request_to_the_runner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A call that can take the whole timeout must fit in the window, or the pod is killed while it
    waits for the runner."""
    env(monkeypatch, INGEST_REQUEST_TIMEOUT_SECONDS="60", INGEST_LIVENESS_SECONDS="244")
    with pytest.raises(RuntimeError, match="INGEST_LIVENESS_SECONDS"):
        get_settings()
    env(monkeypatch, INGEST_REQUEST_TIMEOUT_SECONDS="60", INGEST_LIVENESS_SECONDS="246")
    assert get_settings().liveness_seconds == 246


def test_the_health_port_must_be_a_port(monkeypatch: pytest.MonkeyPatch) -> None:
    env(monkeypatch, INGEST_HEALTH_PORT="70000")
    with pytest.raises(RuntimeError, match="INGEST_HEALTH_PORT"):
        get_settings()


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("INGEST_REQUEST_TIMEOUT_SECONDS", "inf"),
        ("INGEST_RETRY_BASE_SECONDS", "nan"),
        ("INGEST_LIVENESS_SECONDS", "inf"),
        ("INGEST_HEALTH_PORT", "8008.5"),
        ("INGEST_MAX_CONFLICT_ATTEMPTS", "2.5"),
        ("INGEST_ESCALATE_EVERY", "nan"),
    ],
)
def test_a_value_that_is_not_finite_or_not_whole_is_a_configuration_error(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    """It must be the RuntimeError the entry point turns into exit 2, not an OverflowError."""
    env(monkeypatch, **{name: value})
    with pytest.raises(RuntimeError, match=name):
        get_settings()
