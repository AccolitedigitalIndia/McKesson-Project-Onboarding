"""Service settings, read from environment variables (and an optional `.env`).

Nothing here is a secret except the runner's ``timer-listener`` key and, locally, a Service Bus
connection string. A deployed listener signs in to Service Bus with its managed identity: a
connection string is accepted only when ENVIRONMENT is ``local``. An unset ENVIRONMENT counts as
production (ADR-0007).
"""

from __future__ import annotations

from typing import Literal, Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# The runner refuses a key shorter than this (``MIN_TOKEN_LENGTH`` in its config).
MIN_KEY_LENGTH = 24


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    service_name: str = "timer-listener"
    environment: str = "production"
    log_level: str = "info"
    log_format: Literal["json", "pretty"] = "json"

    # The workflow runner's timer door (POST {runner_url}/timer-events), and this service's own key:
    # the runner's ``timer-listener`` caller. It admits only that route, and that route delivers
    # only a timer the runner recorded: a stolen key cannot raise any other event.
    runner_url: str
    runner_timer_key: SecretStr
    runner_timeout_seconds: float = Field(default=10.0, gt=0)

    servicebus_namespace: str | None = None  # fully qualified, e.g. x.servicebus.windows.net
    servicebus_queue: str | None = None
    servicebus_connection_string: SecretStr | None = None  # ENVIRONMENT=local only
    # Off in tests and wherever only the health routes are wanted.
    receiver_enabled: bool = True

    @model_validator(mode="after")
    def _check(self) -> Self:
        if len(self.runner_timer_key.get_secret_value().strip()) < MIN_KEY_LENGTH:
            raise ValueError(f"RUNNER_TIMER_KEY must be at least {MIN_KEY_LENGTH} characters")
        local = self.environment.strip().lower() == "local"
        if self.servicebus_connection_string is not None and not local:
            raise ValueError(
                "SERVICEBUS_CONNECTION_STRING is accepted only with ENVIRONMENT=local: "
                "a deployed listener signs in with its managed identity"
            )
        if self.receiver_enabled:
            if not self.servicebus_queue:
                raise ValueError("SERVICEBUS_QUEUE is required")
            if not (self.servicebus_namespace or self.servicebus_connection_string):
                raise ValueError(
                    "SERVICEBUS_NAMESPACE is required (or, with ENVIRONMENT=local, "
                    "SERVICEBUS_CONNECTION_STRING)"
                )
        return self


def get_settings() -> Settings:
    return Settings()
