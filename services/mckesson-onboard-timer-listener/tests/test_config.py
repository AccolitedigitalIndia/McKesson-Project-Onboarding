from __future__ import annotations

import pytest
from app.config import Settings
from pydantic import ValidationError

KEY = "k" * 24


def _settings(**over: object) -> Settings:
    base: dict[str, object] = {
        "runner_url": "http://runner:8004",
        "runner_event_source_key": KEY,
        "servicebus_namespace": "x.servicebus.windows.net",
        "servicebus_queue": "timers",
    }
    return Settings(**{**base, **over})  # type: ignore[arg-type]


def test_a_complete_configuration_is_accepted() -> None:
    assert _settings().servicebus_queue == "timers"


def test_a_connection_string_is_refused_outside_local() -> None:
    with pytest.raises(ValidationError, match="CONNECTION_STRING"):
        _settings(
            servicebus_namespace=None,
            servicebus_connection_string="Endpoint=sb://x/;SharedAccessKey=k",
            environment="dev",
        )


def test_a_connection_string_is_accepted_locally() -> None:
    s = _settings(
        servicebus_namespace=None,
        servicebus_connection_string="Endpoint=sb://x/;SharedAccessKey=k",
        environment="local",
    )
    assert s.servicebus_connection_string is not None


def test_a_short_runner_key_is_refused() -> None:
    with pytest.raises(ValidationError, match="at least 24"):
        _settings(runner_event_source_key="short")


def test_without_a_namespace_or_connection_string_it_refuses_to_start() -> None:
    with pytest.raises(ValidationError, match="SERVICEBUS_NAMESPACE"):
        _settings(servicebus_namespace=None)


def test_the_receiver_can_be_switched_off_without_service_bus_settings() -> None:
    s = _settings(servicebus_namespace=None, servicebus_queue=None, receiver_enabled=False)
    assert s.receiver_enabled is False
