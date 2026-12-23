"""Turning the archive on from the environment."""

from __future__ import annotations

import pytest

from integration_storage import start_integration_archive_from_env


def test_off_by_default() -> None:
    config, sink = start_integration_archive_from_env({})
    assert config.enabled is False and sink is None


def test_a_bad_setting_stops_the_start() -> None:
    with pytest.raises(ValueError):
        start_integration_archive_from_env({"INTEGRATION_AUDIT_ENABLED": "true"})  # no account URL


async def test_enabled_starts_the_sink() -> None:
    env = {
        "INTEGRATION_AUDIT_ENABLED": "true",
        "INTEGRATION_AUDIT_ACCOUNT_URL": "https://acct.blob.core.windows.net",
    }
    config, sink = start_integration_archive_from_env(env)
    assert config.enabled and sink is not None
    await sink.aclose()
