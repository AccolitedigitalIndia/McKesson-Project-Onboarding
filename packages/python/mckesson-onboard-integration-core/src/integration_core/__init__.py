"""The shared layer for calling third-party APIs from workflow steps (ADR-0010)."""

from integration_core.errors import (
    AuthError,
    IntegrationError,
    OutcomeUnknownError,
    PermanentError,
    RetryableError,
    UnexpectedResponseError,
)
from integration_core.exchange import ExchangeRecord, ExchangeSink
from integration_core.ratelimit import RateLimiter
from integration_core.retry import RetryPolicy
from integration_core.transport import HttpTransport, Timeouts, check_status

__all__ = [
    "AuthError",
    "ExchangeRecord",
    "ExchangeSink",
    "HttpTransport",
    "IntegrationError",
    "OutcomeUnknownError",
    "PermanentError",
    "RateLimiter",
    "RetryPolicy",
    "RetryableError",
    "Timeouts",
    "UnexpectedResponseError",
    "check_status",
]
