"""The registry: which third-party services exist and how each is called.

One `ServiceConfig` per service. Adding a service is adding an enum member, a context model in
`contexts`, and an entry in `SERVICES`; the executor does not change.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from types import MappingProxyType
from typing import Any, Literal

from pydantic import BaseModel, ValidationError

from thirdparty_client.contexts import NpiLookupContext, NpiSearchContext
from thirdparty_client.errors import ContextError


class ThirdPartyService(StrEnum):
    NPI_LOOKUP = "npi_lookup"
    NPI_SEARCH = "npi_search"


class AuthType(StrEnum):
    NONE = "none"
    BASIC = "basic"
    API_KEY = "api_key"


@dataclass(frozen=True)
class RetryPolicy:
    """Only idempotent (GET) calls are retried. See `retry`."""

    max_attempts: int = 3
    base_delay_s: float = 0.5
    max_delay_s: float = 4.0
    retry_after_cap_s: float = 10.0
    # Time since the call began after which no retry is started: a retry whose wait would end past
    # it is not made, so one `execute` cannot hold its caller for attempts x (timeout + wait).
    total_budget_s: float = 30.0


@dataclass(frozen=True)
class ServiceConfig:
    name: str
    base_url: str
    path: str
    method: Literal["GET"]
    auth: AuthType
    context_model: type[BaseModel]
    query_map: Mapping[str, str]  # query parameter -> context field
    static_query: Mapping[str, str] = field(default_factory=dict)
    timeout_s: float = 10.0
    connect_timeout_s: float = 5.0
    max_body_bytes: int = 5 * 1024 * 1024
    retry: RetryPolicy = field(default_factory=RetryPolicy)
    archive: bool = True  # switch off for a service whose payloads may not be stored
    credentials_ref: str | None = None  # a name in the secret store, never the secret itself
    api_key_header: str = "X-API-Key"

    def __post_init__(self) -> None:
        if not self.base_url.startswith("https://"):
            raise ValueError(f"{self.name}: base_url must be https")
        if self.auth is not AuthType.NONE and not self.credentials_ref:
            raise ValueError(f"{self.name}: credentials_ref is required for {self.auth} auth")
        if self.retry.max_attempts < 1:
            raise ValueError(f"{self.name}: retry.max_attempts must be at least 1")
        if self.retry.total_budget_s <= 0:
            raise ValueError(f"{self.name}: retry.total_budget_s must be greater than 0")


_NPI_BASE = "https://npiregistry.cms.hhs.gov"

SERVICES: Mapping[ThirdPartyService, ServiceConfig] = MappingProxyType(
    {
        ThirdPartyService.NPI_LOOKUP: ServiceConfig(
            name=ThirdPartyService.NPI_LOOKUP.value,
            base_url=_NPI_BASE,
            path="/api/",
            method="GET",
            auth=AuthType.NONE,
            context_model=NpiLookupContext,
            query_map={"number": "npi"},
            static_query={"version": "2.1"},
        ),
        ThirdPartyService.NPI_SEARCH: ServiceConfig(
            name=ThirdPartyService.NPI_SEARCH.value,
            base_url=_NPI_BASE,
            path="/api/",
            method="GET",
            auth=AuthType.NONE,
            context_model=NpiSearchContext,
            query_map={
                name: name
                for name in (
                    "first_name",
                    "last_name",
                    "organization_name",
                    "taxonomy_description",
                    "postal_code",
                    "city",
                    "state",
                    "enumeration_type",
                    "limit",
                    "skip",
                )
            },
            static_query={"version": "2.1"},
        ),
    }
)


def validate_context(config: ServiceConfig, raw: Mapping[str, Any]) -> BaseModel:
    """The context as its model, or `ContextError` (field names and messages, never the values)."""
    try:
        return config.context_model.model_validate(dict(raw))
    except ValidationError as exc:
        raise ContextError(
            [
                {
                    "field": ".".join(str(part) for part in error["loc"]) or "(context)",
                    "message": error["msg"],
                }
                for error in exc.errors(include_input=False, include_url=False)
            ]
        ) from None
