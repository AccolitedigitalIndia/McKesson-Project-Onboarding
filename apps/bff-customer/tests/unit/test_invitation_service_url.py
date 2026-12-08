"""INVITATION_SERVICE_URL: plain http only for an in-cluster Service name, https for the rest."""

from __future__ import annotations

import pytest
from auth_core.session_login import ConfigError


@pytest.mark.parametrize(
    "value",
    [
        "http://invitation-service:8007",
        "http://invitation-service:8007/",
        "http://invitation-service.bounteous-mack-onboard-dev.svc:8007",
        "http://invitation-service.bounteous-mack-onboard-dev.svc.cluster.local:8007",
        "https://mck.dev-bounteous.com",
    ],
)
def test_accepted_outside_local(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    from app.signin.config import load_signin_config

    monkeypatch.setenv("ENVIRONMENT", "dev")
    monkeypatch.setenv("INVITATION_SERVICE_URL", value)
    assert load_signin_config().invitation_service_url == value.rstrip("/")


@pytest.mark.parametrize(
    "value",
    [
        "http://mck.dev-bounteous.com",
        "http://invitations.example.com:8007",
        "http://invitation-service@evil.example.com",
        "ftp://invitation-service:8007",
    ],
)
def test_refused_outside_local(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    from app.signin.config import load_signin_config

    monkeypatch.setenv("ENVIRONMENT", "dev")
    monkeypatch.setenv("INVITATION_SERVICE_URL", value)
    with pytest.raises(ConfigError):
        load_signin_config()


def test_unset_means_not_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.signin.config import load_signin_config

    monkeypatch.setenv("ENVIRONMENT", "dev")
    monkeypatch.delenv("INVITATION_SERVICE_URL", raising=False)
    assert load_signin_config().invitation_service_url == ""
