"""The NPI settings from the environment."""

from __future__ import annotations

import pytest
from integration_core import Timeouts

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
        "NPI_TIMEOUT_REQUEST_SECONDS",
        "NPI_TIMEOUT_RESPONSE_SECONDS",
        "INTEGRATION_TIMEOUT_RESPONSE_SECONDS",
        "INTEGRATION_AUDIT_ENABLED",
        "INTEGRATION_AUDIT_MAX_BODY_BYTES",
        "NPI_ARCHIVE_BODIES",
        "NPI_OAUTH_CLIENT_ID",
        "NPI_OAUTH_CLIENT_SECRET",
        "INTEGRATION_AUDIT_ACCOUNT_URL",
        "NPI_TIMEOUT_TOTAL_SECONDS",
        "NPI_RATE_LIMIT_PER_SECOND",
        "NPI_RATE_LIMIT_BURST",
        "NPI_MAX_RETRIES",
        "NPI_OAUTH_TOKEN_URL",
        "INTEGRATION_TIMEOUT_TOTAL_SECONDS",
        "EXECUTOR_SEND_TIMEOUT_SECONDS",
        "ENVIRONMENT",
    ):
        monkeypatch.delenv(name, raising=False)


def test_the_defaults_are_the_simulated_lookup_and_the_standard_limits() -> None:
    npi = get_settings().npi
    assert npi.live is False and npi.mode == ""
    assert npi.base_url == "https://npiregistry.cms.hhs.gov/api/" and npi.api_version == "2.1"
    assert npi.timeouts == Timeouts(connect=3.0, request=10.0, response=5.0, total=8.0)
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
    assert (npi.timeouts.total, npi.rate_per_second) == (12.5, 2.0)
    assert (npi.rate_burst, npi.max_retries) == (4, 0)


@pytest.mark.parametrize(
    ("name", "value", "message"),
    [
        ("NPI_MODE", "simulated", "NPI_MODE must be one of"),
        ("NPI_MODE", "yes", "NPI_MODE must be one of"),
        ("NPI_BASE_URL", "http://registry.example/", "must be an https"),
        ("NPI_BASE_URL", "registry.example", "must be an https"),
        ("NPI_TIMEOUT_RESPONSE_SECONDS", "0", "timeouts must be positive"),
        ("NPI_TIMEOUT_READ_SECONDS", "0", "timeouts must be positive"),
        ("INTEGRATION_AUDIT_MAX_BODY_BYTES", "nan", "MAX_BODY_BYTES"),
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


def test_the_framework_timeouts_apply_unless_the_vendor_sets_its_own(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("INTEGRATION_TIMEOUT_RESPONSE_SECONDS", "6")
    monkeypatch.setenv("NPI_TIMEOUT_REQUEST_SECONDS", "4")
    timeouts = get_settings().npi.timeouts
    assert (timeouts.response, timeouts.request) == (6.0, 4.0)


def test_the_old_read_timeout_name_still_sets_the_response_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NPI_TIMEOUT_READ_SECONDS", "7")
    assert get_settings().npi.timeouts.response == 7.0


def test_the_audit_is_off_unless_switched_on(monkeypatch: pytest.MonkeyPatch) -> None:
    assert get_settings().audit.enabled is False
    monkeypatch.setenv("INTEGRATION_AUDIT_ENABLED", "true")
    monkeypatch.setenv("INTEGRATION_AUDIT_ACCOUNT_URL", "https://a.blob.core.windows.net")
    assert get_settings().audit.enabled is True


def test_the_default_timeouts_fit_the_call_budget_when_live(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NPI_MODE", "live")
    assert get_settings().npi.live  # 3 * 8 + 5 = 29 s, inside the 30 s catalog timeout


@pytest.mark.parametrize(
    ("name", "value"),
    [
        # a framework-wide total overrides the NPI default without anyone noticing
        ("INTEGRATION_TIMEOUT_TOTAL_SECONDS", "20"),
        ("NPI_TIMEOUT_TOTAL_SECONDS", "12"),
        ("NPI_MAX_RETRIES", "5"),
        ("EXECUTOR_SEND_TIMEOUT_SECONDS", "20"),
    ],
)
def test_a_live_call_that_can_outlast_its_budget_stops_the_start(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv("NPI_MODE", "live")
    # a lookup is tried twice inside one send: keep that start-up rule out of the way
    monkeypatch.setenv("LOOKUP_TIMEOUT_SECONDS", "5")
    monkeypatch.setenv(name, value)
    with pytest.raises(RuntimeError, match="worst case"):
        get_settings()


def test_an_oauth_token_request_counts_against_the_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NPI_MODE", "live")
    monkeypatch.setenv("NPI_OAUTH_TOKEN_URL", "https://login.example/token")
    monkeypatch.setenv("NPI_OAUTH_CLIENT_ID", "cid")
    monkeypatch.setenv("NPI_OAUTH_CLIENT_SECRET", "s3cret")
    with pytest.raises(RuntimeError, match="worst case"):  # 29 + 8 > 30
        get_settings()


def test_the_budget_is_not_checked_when_the_lookup_is_not_live(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NPI_TIMEOUT_TOTAL_SECONDS", "25")
    assert get_settings().npi.timeouts.total == 25.0


def test_bodies_are_not_archived_unless_asked_for(monkeypatch: pytest.MonkeyPatch) -> None:
    assert get_settings().npi.archive_bodies is False
    monkeypatch.setenv("NPI_ARCHIVE_BODIES", "true")
    assert get_settings().npi.archive_bodies is True


def test_a_partial_oauth_setting_stops_the_start_without_the_secret(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("NPI_OAUTH_TOKEN_URL", "https://login.example/token")
    monkeypatch.setenv("NPI_OAUTH_CLIENT_ID", "cid")
    with pytest.raises(RuntimeError, match="NPI_OAUTH_CLIENT_SECRET"):
        get_settings()
