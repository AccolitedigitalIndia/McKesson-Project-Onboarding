"""The NPI settings from the environment."""

from __future__ import annotations

import pytest

from app.config import get_settings

TOKEN = "t" * 24


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://x@localhost/db")
    monkeypatch.setenv("WORKFLOW_RUNNER_TOKENS", '{"event-source": "' + TOKEN + '"}')
    for name in (
        "NPI_MODE",
        "NPI_BASE_URL",
        "NPI_API_VERSION",
        "NPI_TIMEOUT_CONNECT_SECONDS",
        "NPI_TIMEOUT_READ_SECONDS",
        "NPI_TIMEOUT_TOTAL_SECONDS",
        "NPI_RATE_LIMIT_PER_SECOND",
        "NPI_RATE_LIMIT_BURST",
        "NPI_MAX_RETRIES",
        "ENVIRONMENT",
    ):
        monkeypatch.delenv(name, raising=False)


def test_the_defaults_are_the_simulated_lookup_and_the_standard_limits() -> None:
    npi = get_settings().npi
    assert npi.live is False and npi.mode == ""
    assert npi.base_url == "https://npiregistry.cms.hhs.gov/api/" and npi.api_version == "2.1"
    assert (npi.connect_timeout_seconds, npi.read_timeout_seconds) == (3.0, 10.0)
    assert npi.total_timeout_seconds == 30.0
    assert (npi.rate_per_second, npi.rate_burst, npi.max_retries) == (5.0, 10, 2)


def test_live_is_switched_on_by_the_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NPI_MODE", " LIVE ")
    assert get_settings().npi.live is True


def test_every_setting_can_be_changed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NPI_BASE_URL", "https://registry.example/v3/")
    monkeypatch.setenv("NPI_API_VERSION", "3.0")
    monkeypatch.setenv("NPI_TIMEOUT_TOTAL_SECONDS", "12.5")
    monkeypatch.setenv("NPI_RATE_LIMIT_PER_SECOND", "2")
    monkeypatch.setenv("NPI_RATE_LIMIT_BURST", "4")
    monkeypatch.setenv("NPI_MAX_RETRIES", "0")
    npi = get_settings().npi
    assert (npi.base_url, npi.api_version) == ("https://registry.example/v3/", "3.0")
    assert (npi.total_timeout_seconds, npi.rate_per_second) == (12.5, 2.0)
    assert (npi.rate_burst, npi.max_retries) == (4, 0)


@pytest.mark.parametrize(
    ("name", "value", "message"),
    [
        ("NPI_MODE", "simulated", "NPI_MODE must be one of"),
        ("NPI_MODE", "yes", "NPI_MODE must be one of"),
        ("NPI_BASE_URL", "http://registry.example/", "must be an https"),
        ("NPI_BASE_URL", "registry.example", "must be an https"),
        ("NPI_TIMEOUT_READ_SECONDS", "0", "must be more than 0"),
        ("NPI_RATE_LIMIT_PER_SECOND", "fast", "number of seconds"),
        ("NPI_RATE_LIMIT_BURST", "0", "at least 1"),
        ("NPI_MAX_RETRIES", "-1", "at least 0"),
    ],
)
def test_a_bad_value_stops_the_start(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str, message: str
) -> None:
    monkeypatch.setenv(name, value)
    with pytest.raises(RuntimeError, match=message):
        get_settings()


def test_plain_http_is_allowed_only_locally(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NPI_BASE_URL", "http://localhost:9000/api/")
    monkeypatch.setenv("ENVIRONMENT", "local")
    assert get_settings().npi.base_url == "http://localhost:9000/api/"
