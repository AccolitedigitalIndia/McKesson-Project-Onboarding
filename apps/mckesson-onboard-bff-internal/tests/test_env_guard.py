"""WF_RUNNER_UI and TEMPORAL_UI_PROXY stop the boot anywhere but local, dev and qa."""

from __future__ import annotations

import pytest
from app.env_guard import switch_is_on
from app.routes import temporal_ui, wf_runner


@pytest.mark.parametrize("environment", ["local", "development", "dev", "qa", " QA "])
def test_the_switch_is_allowed_in_test_environments(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    monkeypatch.setenv("ENVIRONMENT", environment)
    monkeypatch.setenv("WF_RUNNER_UI", "true")
    assert switch_is_on("WF_RUNNER_UI")


@pytest.mark.parametrize("environment", ["prod", "production", "stage", ""])
def test_the_switch_stops_the_boot_elsewhere(
    monkeypatch: pytest.MonkeyPatch, environment: str
) -> None:
    monkeypatch.setenv("ENVIRONMENT", environment)
    for flag, enabled in (
        ("WF_RUNNER_UI", wf_runner.enabled),
        ("TEMPORAL_UI_PROXY", temporal_ui.enabled),
    ):
        monkeypatch.setenv(flag, "true")
        with pytest.raises(RuntimeError, match=flag):
            enabled()
        monkeypatch.delenv(flag)


def test_an_unset_environment_counts_as_production(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ENVIRONMENT", raising=False)
    monkeypatch.setenv("TEMPORAL_UI_PROXY", "true")
    with pytest.raises(RuntimeError):
        temporal_ui.enabled()


@pytest.mark.parametrize("environment", ["prod", "", "dev"])
def test_off_is_always_fine(monkeypatch: pytest.MonkeyPatch, environment: str) -> None:
    monkeypatch.setenv("ENVIRONMENT", environment)
    monkeypatch.delenv("WF_RUNNER_UI", raising=False)
    monkeypatch.setenv("TEMPORAL_UI_PROXY", "false")
    assert not wf_runner.enabled()
    assert not temporal_ui.enabled()
