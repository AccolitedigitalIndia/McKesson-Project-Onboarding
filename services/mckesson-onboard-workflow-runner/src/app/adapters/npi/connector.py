"""The HTTP side of the NPI registry: one GET, read through the parser of the configured version.

The base URL and the API version are configuration (``NPI_BASE_URL``, ``NPI_API_VERSION``), so a
change of address or version is not a code change (ADR-0011 D14). Retry, timeouts, the rate limit
and the correlation id come from the shared transport.

No credentials: the registry is public. Nothing here logs the NPI or the answer.
"""

from __future__ import annotations

from typing import Any

import httpx
from integration_core import (
    AuditConfig,
    ExchangeSink,
    HttpTransport,
    OAuthClientCredentials,
    RateLimiter,
    RetryPolicy,
    UnexpectedResponseError,
    check_status,
)

from app.adapters.base import AdapterContext
from app.adapters.npi.parsers import ADAPTER, OPERATION, PARSERS, Parser
from app.config import NpiSettings


class NpiConnector:
    def __init__(
        self, transport: HttpTransport, *, base_url: str, api_version: str, parser: Parser
    ) -> None:
        self._transport = transport
        self._base_url = base_url
        self._api_version = api_version
        self._parser = parser

    async def find(self, npi: str, ctx: AdapterContext) -> dict[str, Any] | None:
        """The registry's answer for this NPI, or None if it does not know it. Raises an
        ``IntegrationError`` when the registry cannot be reached or answers in a way we cannot read.
        """
        # a read: asking again is harmless, whatever the catalog row says
        response = await self._transport.request(
            "GET",
            self._base_url,
            operation=OPERATION,
            params={"version": self._api_version, "number": npi},
            idempotent=True,
        )
        check_status(response, adapter=ADAPTER, operation=OPERATION)
        try:
            body = response.json()
        except ValueError:
            raise UnexpectedResponseError(
                "the answer is not JSON", adapter=ADAPTER, operation=OPERATION, code="not_json"
            ) from None
        result = self._parser(body)
        if result is not None and result.get("npi") != npi:
            # the registry answered for another number: never record that as this one's answer
            raise UnexpectedResponseError(
                "the answer is for a different number",
                adapter=ADAPTER,
                operation=OPERATION,
                code="wrong_number",
            )
        return result


def build_npi_connector(
    settings: NpiSettings,
    http: httpx.AsyncClient,
    *,
    audit: AuditConfig | None = None,
    sink: ExchangeSink | None = None,
) -> NpiConnector:
    """The connector for the settings. ``http`` is the ``httpx.AsyncClient`` the app owns and
    closes. ``audit`` and ``sink`` say what is archived of each exchange (nothing without both).
    Refuses to start (``RuntimeError``) for an API version it has no parser for."""
    parser = PARSERS.get(settings.api_version)
    if parser is None:
        raise RuntimeError(
            f"NPI_API_VERSION {settings.api_version!r} has no parser (known: {', '.join(PARSERS)})"
        )
    transport = HttpTransport(
        http,
        adapter=ADAPTER,
        retry=RetryPolicy(max_retries=settings.max_retries),
        timeouts=settings.timeouts,
        audit=audit,
        # off unless NPI_ARCHIVE_BODIES: the answers hold provider names, addresses and numbers
        store_bodies=settings.archive_bodies,
        sink=sink,
        limiter=RateLimiter(settings.rate_per_second, settings.rate_burst),
        # None unless NPI_OAUTH_TOKEN_URL is set: the public registry needs no token
        auth=OAuthClientCredentials.from_env(ADAPTER, http, timeouts=settings.timeouts),
    )
    return NpiConnector(
        transport, base_url=settings.base_url, api_version=settings.api_version, parser=parser
    )
