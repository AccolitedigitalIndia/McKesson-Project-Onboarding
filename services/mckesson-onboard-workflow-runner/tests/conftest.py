"""Settings the runner cannot start without: the services it calls. Every unit test that builds
``get_settings()`` gets them; a test about a missing one removes it itself."""

from __future__ import annotations

import pytest

SERVICE_ENV = {
    "CASE_SERVICE_URL": "http://case-service:8006",
    "CASE_SERVICE_TOKEN": "case-service-key-0123456789-abcdef",
    "USER_SERVICE_URL": "http://user-service:8003",
    "USER_SERVICE_TOKEN": "user-service-key-0123456789-abcdef",
}


@pytest.fixture(autouse=True)
def _service_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name, value in SERVICE_ENV.items():
        monkeypatch.setenv(name, value)
