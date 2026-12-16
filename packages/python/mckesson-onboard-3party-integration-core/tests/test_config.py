"""The framework-level timeout and audit settings."""

from __future__ import annotations

from datetime import datetime

import httpx
import pytest

from integration_core import AuditConfig, HttpTransport, Timeouts
from integration_core.exchange import ExchangeRecord


def test_timeouts_default_when_nothing_is_set() -> None:
    assert Timeouts.from_env("NPI", {}) == Timeouts(connect=3, request=10, response=10, total=30)


def test_vendor_timeout_beats_framework_timeout_beats_default() -> None:
    env = {
        "INTEGRATION_TIMEOUT_RESPONSE_SECONDS": "7",
        "INTEGRATION_TIMEOUT_TOTAL_SECONDS": "20",
        "NPI_TIMEOUT_TOTAL_SECONDS": "12",
    }
    t = Timeouts.from_env("npi", env)
    assert (t.response, t.total, t.connect) == (7, 12, 3)
    assert Timeouts.from_env("other", env).total == 20


@pytest.mark.parametrize("value", ["0", "-1", "soon"])
def test_a_bad_timeout_stops_the_start(value: str) -> None:
    with pytest.raises(ValueError):
        Timeouts.from_env("NPI", {"NPI_TIMEOUT_REQUEST_SECONDS": value})


def test_audit_is_off_by_default() -> None:
    assert AuditConfig.from_env({}).enabled is False


def test_audit_reads_the_environment() -> None:
    cfg = AuditConfig.from_env(
        {
            "INTEGRATION_AUDIT_ENABLED": "true",
            "INTEGRATION_AUDIT_ACCOUNT_URL": "https://acct.blob.core.windows.net/",
            "INTEGRATION_AUDIT_STORE_BODIES": "false",
            "INTEGRATION_AUDIT_HOT_DAYS": "14",
            "INTEGRATION_AUDIT_COLD_TIER": "Archive",
            "INTEGRATION_AUDIT_DELETE_AFTER_DAYS": "365",
            "INTEGRATION_AUDIT_PATH_PREFIX": "/audit/",
        }
    )
    assert cfg.enabled and not cfg.store_bodies
    assert cfg.account_url == "https://acct.blob.core.windows.net" and cfg.blob_tier == "Archive"
    assert (cfg.hot_days, cfg.cold_tier, cfg.delete_after_days, cfg.path_prefix) == (
        14,
        "archive",
        365,
        "audit",
    )


@pytest.mark.parametrize(
    "env",
    [
        {"INTEGRATION_AUDIT_COLD_TIER": "freezer"},
        {"INTEGRATION_AUDIT_MAX_BODY_BYTES": "0"},
        {"INTEGRATION_AUDIT_HOT_DAYS": "-1"},
        {"INTEGRATION_AUDIT_HOT_DAYS": "90", "INTEGRATION_AUDIT_DELETE_AFTER_DAYS": "30"},
        {"INTEGRATION_AUDIT_ENABLED": "maybe"},
        {"INTEGRATION_AUDIT_ENABLED": "true"},  # no account URL
        {
            "INTEGRATION_AUDIT_ENABLED": "true",
            "INTEGRATION_AUDIT_ACCOUNT_URL": "http://acct.blob.core.windows.net",
        },
        {
            "INTEGRATION_AUDIT_ENABLED": "true",
            "INTEGRATION_AUDIT_ACCOUNT_URL": "https://a.blob.core.windows.net",
            "INTEGRATION_AUDIT_CONTAINER": "",
        },
    ],
)
def test_a_bad_audit_setting_stops_the_start(env: dict[str, str]) -> None:
    with pytest.raises(ValueError):
        AuditConfig.from_env(env)


def test_lifecycle_rule_moves_to_the_cold_tier_then_deletes() -> None:
    rule = AuditConfig(hot_days=30, cold_tier="cold", delete_after_days=400).lifecycle_rule()
    base = rule["definition"]["actions"]["baseBlob"]
    assert base["tierToCold"] == {"daysAfterModificationGreaterThan": 30}
    assert base["delete"] == {"daysAfterModificationGreaterThan": 400}
    assert rule["definition"]["filters"]["prefixMatch"] == ["integration-audit/exchanges/"]


def test_blob_path_is_by_day_adapter_and_operation() -> None:
    path = AuditConfig().blob_path("npi", "lookup", "req-1", 2, datetime(2026, 3, 4, 5, 6, 7))
    assert path == "exchanges/2026/03/04/npi/lookup/req-1-2.json"


URL = "https://acct.blob.core.windows.net"


class _Sink:
    def __init__(self) -> None:
        self.records: list[ExchangeRecord] = []

    async def record(self, record: ExchangeRecord) -> None:
        self.records.append(record)


async def _call(audit: AuditConfig | None, sink: _Sink) -> None:
    http = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"access_token": "t0k"}))
    )
    transport = HttpTransport(http, adapter="v", sink=sink, audit=audit)
    await transport.request(
        "POST", "https://v.example/x", operation="v.op", idempotent=True, json={"password": "p"}
    )


async def test_nothing_is_archived_unless_the_audit_is_enabled() -> None:
    sink = _Sink()
    await _call(None, sink)
    assert sink.records == []


async def test_an_enabled_audit_archives_redacted_bodies_and_can_drop_them() -> None:
    sink = _Sink()
    await _call(AuditConfig(enabled=True, account_url=URL), sink)
    rec = sink.records[0]
    assert "t0k" not in (rec.response_body or "") and 'p"' not in (rec.request_body or "")
    sink2 = _Sink()
    await _call(AuditConfig(enabled=True, account_url=URL, store_bodies=False), sink2)
    assert sink2.records[0].request_body is None and sink2.records[0].response_body is None
