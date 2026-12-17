"""The shared layer for calling third-party APIs from workflow steps (ADR-0010)."""

from integration_core.auth import OAuthClientCredentials, OAuthConfig, RequestAuth
from integration_core.config import AuditConfig, Timeouts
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
from integration_core.retry import RetryPolicy, worst_case_seconds
from integration_core.transport import HttpTransport, check_status

__all__ = [
    "AuditConfig",
    "AuthError",
    "ExchangeRecord",
    "ExchangeSink",
    "HttpTransport",
    "IntegrationError",
    "OAuthClientCredentials",
    "OAuthConfig",
    "OutcomeUnknownError",
    "PermanentError",
    "RateLimiter",
    "RequestAuth",
    "RetryPolicy",
    "RetryableError",
    "Timeouts",
    "UnexpectedResponseError",
    "check_status",
    "worst_case_seconds",
]
