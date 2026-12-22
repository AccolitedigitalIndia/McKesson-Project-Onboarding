"""The settings that keep a slow service from tying up the runner (PR 89 review, item 6)."""

from __future__ import annotations

import pytest

from app.clients import ServiceClients
from app.config import Settings, get_settings

TOKEN = "t" * 24
REQUIRED = {
    "DATABASE_URL": "postgresql://x@localhost/db",
    "WORKFLOW_RUNNER_TOKENS": '{"event-source": "' + TOKEN + '"}',
    "CASE_SERVICE_URL": "http://case-service:8006",
    "CASE_SERVICE_TOKEN": TOKEN,
    "USER_SERVICE_URL": "http://user-service:8003",
    "USER_SERVICE_TOKEN": TOKEN,
}
OPTIONAL = (
    "SERVICE_TIMEOUT_SECONDS",
    "INTAKE_CONCURRENCY",
    "INTAKE_WAIT_SECONDS",
    "DB_POOL_SIZE",
    "ORPHAN_CASE_AGE_SECONDS",
)


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    for name, value in REQUIRED.items():
        monkeypatch.setenv(name, value)
    for name in OPTIONAL:
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_the_defaults_are_short_and_leave_the_overflow_connections_free(
    env: pytest.MonkeyPatch,
) -> None:
    settings = get_settings()
    assert settings.service_timeout_seconds == 5.0  # was a fixed 10 seconds
    assert settings.intake_wait_seconds == 5.0
    assert settings.pool_size == 5 and settings.intake_slots == 5  # the pool, not pool + overflow


def test_the_cap_follows_the_pool_unless_it_is_set(env: pytest.MonkeyPatch) -> None:
    env.setenv("DB_POOL_SIZE", "8")
    assert get_settings().intake_slots == 8
    env.setenv("INTAKE_CONCURRENCY", "3")
    assert get_settings().intake_slots == 3


def test_the_limits_are_read_from_the_environment(env: pytest.MonkeyPatch) -> None:
    env.setenv("SERVICE_TIMEOUT_SECONDS", "1.5")
    env.setenv("INTAKE_WAIT_SECONDS", "0.25")
    settings = get_settings()
    assert (settings.service_timeout_seconds, settings.intake_wait_seconds) == (1.5, 0.25)


@pytest.mark.parametrize(
    "name, value",
    [
        ("SERVICE_TIMEOUT_SECONDS", "0"),
        ("SERVICE_TIMEOUT_SECONDS", "fast"),
        ("INTAKE_WAIT_SECONDS", "-1"),
        ("INTAKE_CONCURRENCY", "0"),
        ("INTAKE_CONCURRENCY", "many"),
    ],
)
def test_a_bad_limit_stops_the_runner_at_start(
    env: pytest.MonkeyPatch, name: str, value: str
) -> None:
    env.setenv(name, value)
    with pytest.raises(RuntimeError, match=name):
        get_settings()


def test_the_orphan_case_age_defaults_to_an_hour_and_is_configurable(
    env: pytest.MonkeyPatch,
) -> None:
    assert get_settings().orphan_case_age_seconds == 3600.0
    env.setenv("ORPHAN_CASE_AGE_SECONDS", "900")
    assert get_settings().orphan_case_age_seconds == 900.0
    env.setenv("ORPHAN_CASE_AGE_SECONDS", "0")
    with pytest.raises(RuntimeError, match="ORPHAN_CASE_AGE_SECONDS"):
        get_settings()


def test_the_service_clients_use_the_timeout_setting() -> None:
    clients = ServiceClients.from_settings(
        Settings(
            database_url="postgresql://x@localhost/db",
            case_service_url="http://case-service:8006",
            case_service_token=TOKEN,
            user_service_url="http://user-service:8003",
            user_service_token=TOKEN,
            service_timeout_seconds=1.5,
        )
    )
    for client in (clients.case, clients.users):
        timeout = client._http.timeout  # noqa: SLF001  (the only way to see what was configured)
        assert (timeout.read, timeout.connect) == (1.5, 1.5)  # connect: the smaller of 2 and 1.5
