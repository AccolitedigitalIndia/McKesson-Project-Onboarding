"""Shared fixtures. Tests never reach Azure or the real runner."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

_NAMES = (
    "RUNNER_URL",
    "RUNNER_EVENT_SOURCE_KEY",
    "SERVICEBUS_NAMESPACE",
    "SERVICEBUS_QUEUE",
    "SERVICEBUS_CONNECTION_STRING",
    "RECEIVER_ENABLED",
    "ENVIRONMENT",
)


@pytest.fixture(autouse=True)
def _isolate_env(monkeypatch: pytest.MonkeyPatch, tmp_path: object) -> Iterator[None]:
    """Never let a developer's .env or environment leak into a test."""
    for name in _NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(str(tmp_path))  # no .env here
    yield
