"""INVITATION_SERVICE_URL: plain http only for invitation-service's own Service name, else https."""

from __future__ import annotations

import pytest
from auth_core.session_login import ConfigError


@pytest.mark.parametrize(
    "value",
    [
        "http://invitation-service:8007",
        "http://invitation-service:8007/",
        "http://invitation-service",  # no port
        "http://invitation-service.bounteous-mack-onboard-dev.svc:8007",
        "http://invitation-service.bounteous-mack-onboard-dev.svc.cluster.local:8007",
        "HTTP://Invitation-Service:8007",  # scheme and host are case-insensitive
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
        # not https, and not invitation-service's Service
        "http://mck.dev-bounteous.com",
        "http://invitations.example.com:8007",
        "ftp://invitation-service:8007",
        # a dot-free name is not necessarily a Service: only invitation-service itself is
        "http://localhost:8007",
        "http://metadata",
        "http://other-service:8007",
        "http://invitation-service-evil:8007",
        "http://invitation-service.svc:8007",  # no namespace
        "http://invitation-service.a.b.svc:8007",  # two labels where the namespace goes
        "http://invitation-service.other.svc.example.com:8007",
        # credentials in the URL (log and debug output), even when the host is the Service
        "http://user:pw@invitation-service:8007",
        "http://user@invitation-service:8007",
        "http://:@invitation-service:8007",
        "http://invitation-service@invitation-service:8007",
        "http://invitation-service@evil.example.com",
        # nothing but scheme, host and port
        "http://invitation-service:8007/x",
        "http://invitation-service:8007/x?y=1",
        "http://invitation-service:8007?y=1",
        "http://invitation-service:8007;p=1",
        "http://invitation-service:8007#frag",
        # a port that is not a port
        "http://invitation-service:abc",
        "http://invitation-service:99999",
    ],
)
def test_refused_outside_local(monkeypatch: pytest.MonkeyPatch, value: str) -> None:
    from app.signin.config import load_signin_config

    monkeypatch.setenv("ENVIRONMENT", "dev")
    monkeypatch.setenv("INVITATION_SERVICE_URL", value)
    with pytest.raises(ConfigError):
        load_signin_config()


def test_local_keeps_the_general_rule(monkeypatch: pytest.MonkeyPatch) -> None:
    """Locally any absolute http(s) URL works (absolute_url); the in-cluster rule is unused."""
    from app.signin.config import load_signin_config

    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.setenv("INVITATION_SERVICE_URL", "http://127.0.0.1:8007")
    assert load_signin_config().invitation_service_url == "http://127.0.0.1:8007"


def test_unset_means_not_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.signin.config import load_signin_config

    monkeypatch.setenv("ENVIRONMENT", "dev")
    monkeypatch.delenv("INVITATION_SERVICE_URL", raising=False)
    assert load_signin_config().invitation_service_url == ""
