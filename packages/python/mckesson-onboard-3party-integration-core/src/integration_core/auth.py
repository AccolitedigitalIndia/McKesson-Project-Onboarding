"""OAuth 2.0 client credentials for vendor calls (ADR-0011).

``OAuthClientCredentials`` gets an access token from the vendor's token endpoint with the
``client_credentials`` grant, keeps it until shortly before it expires, and hands the transport an
``Authorization`` header for every attempt. ``HttpTransport(auth=...)`` applies it to every call it
makes, so a connector never handles a token. After a 401 the transport drops the token, asks for a
new one and repeats the call once.

Configuration, per vendor (``<VENDOR>_OAUTH_*``; the secret comes from Key Vault, see the README):

* ``TOKEN_URL``, ``CLIENT_ID``, ``CLIENT_SECRET``: required together. With ``TOKEN_URL`` unset the
  vendor has no OAuth (``from_env`` returns None).
* ``SCOPE``, ``AUDIENCE``: optional, sent when set.
* ``CLIENT_AUTH``: ``basic`` (default, HTTP Basic) or ``body`` (id and secret in the form).
* ``REFRESH_MARGIN_SECONDS``: renew this long before expiry (default 60).

The token request is not archived (it carries the secret). Nothing here logs a token, a secret or
the vendor's error text.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx
from mckesson_logging import get_logger

from integration_core.config import Timeouts, _integer, _text
from integration_core.errors import AuthError, RetryableError, UnexpectedResponseError

log = get_logger(__name__)

CLIENT_AUTH_STYLES = ("basic", "body")
# used when the vendor does not say how long the token lives
DEFAULT_TOKEN_TTL_SECONDS = 300
_TOKEN_ENDPOINT_BUSY = (429, 500, 502, 503, 504)


class RequestAuth(Protocol):
    """What the transport needs from an authentication scheme."""

    async def headers(self) -> dict[str, str]:
        """The headers to put on the next attempt. Raises an ``IntegrationError``."""
        ...

    async def invalidate(self) -> None:
        """The vendor refused what ``headers`` gave (401): the next call must get a fresh one."""
        ...


@dataclass(frozen=True)
class OAuthConfig:
    token_url: str
    client_id: str
    client_secret: str = field(repr=False)
    scope: str = ""
    audience: str = ""
    client_auth: str = "basic"
    refresh_margin_seconds: int = 60

    def __post_init__(self) -> None:
        if not (self.token_url and self.client_id and self.client_secret):
            raise ValueError("an OAuth config needs a token URL, a client id and a client secret")
        if not self.token_url.startswith("https://"):
            raise ValueError("the OAuth token URL must be https")
        if self.client_auth not in CLIENT_AUTH_STYLES:
            raise ValueError(f"CLIENT_AUTH must be one of {', '.join(CLIENT_AUTH_STYLES)}")
        if self.refresh_margin_seconds < 0:
            raise ValueError("the refresh margin cannot be negative")

    @classmethod
    def from_env(cls, vendor: str, env: Mapping[str, str] | None = None) -> OAuthConfig | None:
        """The vendor's OAuth settings, or None if it has no ``<VENDOR>_OAUTH_TOKEN_URL``.
        Raises ``ValueError`` (naming the variable, never its value) for a partial or bad one."""
        if env is None:
            import os

            env = os.environ
        prefix = f"{vendor.upper()}_OAUTH_"
        token_url = _text(env, f"{prefix}TOKEN_URL", "")
        if not token_url:
            return None
        client_id = _text(env, f"{prefix}CLIENT_ID", "")
        client_secret = _text(env, f"{prefix}CLIENT_SECRET", "")
        missing = [
            prefix + name
            for name, value in (("CLIENT_ID", client_id), ("CLIENT_SECRET", client_secret))
            if not value
        ]
        if missing:
            raise ValueError(f"{prefix}TOKEN_URL is set but {', '.join(missing)} is not")
        return cls(
            token_url=token_url,
            client_id=client_id,
            client_secret=client_secret,
            scope=_text(env, f"{prefix}SCOPE", ""),
            audience=_text(env, f"{prefix}AUDIENCE", ""),
            client_auth=_text(env, f"{prefix}CLIENT_AUTH", "basic").lower(),
            refresh_margin_seconds=_integer(env, f"{prefix}REFRESH_MARGIN_SECONDS", 60),
        )


class OAuthClientCredentials:
    def __init__(
        self,
        config: OAuthConfig,
        http: httpx.AsyncClient,
        *,
        adapter: str,
        timeouts: Timeouts | None = None,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._config = config
        self._http = http
        self._adapter = adapter
        self._timeouts = timeouts or Timeouts()
        self._clock = clock or time.monotonic
        self._header: str | None = None
        self._expires_at = 0.0
        # one token request at a time: concurrent calls wait for it instead of each making one
        self._lock = asyncio.Lock()

    @classmethod
    def from_env(
        cls,
        vendor: str,
        http: httpx.AsyncClient,
        *,
        timeouts: Timeouts | None = None,
        env: Mapping[str, str] | None = None,
    ) -> OAuthClientCredentials | None:
        """The OAuth client for ``vendor``, or None if the vendor has no OAuth configured."""
        config = OAuthConfig.from_env(vendor, env)
        if config is None:
            return None
        return cls(config, http, adapter=vendor.lower(), timeouts=timeouts)

    async def headers(self) -> dict[str, str]:
        async with self._lock:
            if self._header is None or self._clock() >= self._expires_at:
                await self._fetch()
            header = self._header
            if header is None:  # _fetch sets it or raises
                raise RuntimeError("no token after a fetch")
            return {"Authorization": header}

    async def invalidate(self) -> None:
        async with self._lock:
            self._header = None

    async def _fetch(self) -> None:
        config = self._config
        form = {"grant_type": "client_credentials"}
        if config.scope:
            form["scope"] = config.scope
        if config.audience:
            form["audience"] = config.audience
        auth: httpx.BasicAuth | None = None
        if config.client_auth == "basic":
            auth = httpx.BasicAuth(config.client_id, config.client_secret)
        else:
            form["client_id"] = config.client_id
            form["client_secret"] = config.client_secret
        began = time.monotonic()
        try:
            response = await self._http.post(
                config.token_url,
                data=form,
                auth=auth if auth is not None else httpx.USE_CLIENT_DEFAULT,
                headers={"Accept": "application/json"},
                timeout=httpx.Timeout(
                    self._timeouts.total,
                    connect=self._timeouts.connect,
                    read=self._timeouts.response,
                    write=self._timeouts.request,
                ),
            )
        except httpx.HTTPError as exc:
            # asking for a token again is harmless, so the caller may retry later
            self._log("oauth_token_request_failed", began, error_type=type(exc).__name__)
            raise RetryableError(
                "the token endpoint could not be reached",
                adapter=self._adapter,
                operation="oauth_token",
                code=type(exc).__name__,
            ) from None
        status = response.status_code
        if status in _TOKEN_ENDPOINT_BUSY:
            self._log("oauth_token_request_failed", began, status_code=status)
            raise RetryableError(
                "the token endpoint kept failing",
                adapter=self._adapter,
                operation="oauth_token",
                status_code=status,
                code=f"http_{status}",
            )
        if status != 200:
            self._log("oauth_token_request_refused", began, status_code=status)
            raise AuthError(
                "the token endpoint refused the client credentials",
                adapter=self._adapter,
                operation="oauth_token",
                status_code=status,
                code=f"http_{status}",
            )
        token_type, token, ttl = self._read(response)
        self._header = f"{token_type} {token}"
        self._expires_at = self._clock() + max(ttl - config.refresh_margin_seconds, 0)
        self._log("oauth_token_obtained", began, expires_in=ttl)

    def _read(self, response: httpx.Response) -> tuple[str, str, int]:
        try:
            body: Any = response.json()
            token = body["access_token"]
            if not isinstance(token, str) or not token:
                raise ValueError
            ttl = int(body.get("expires_in", DEFAULT_TOKEN_TTL_SECONDS))
            token_type = str(body.get("token_type") or "Bearer")
        except (ValueError, KeyError, TypeError, AttributeError):
            raise UnexpectedResponseError(
                "the token answer is not a token",
                adapter=self._adapter,
                operation="oauth_token",
                code="bad_token_answer",
            ) from None
        # servers write the scheme as "bearer"; the header wants it capitalised
        return ("Bearer" if token_type.lower() == "bearer" else token_type), token, ttl

    def _log(self, event: str, began: float, **fields: Any) -> None:
        emit = log.info if event == "oauth_token_obtained" else log.warning
        emit(
            event,
            adapter=self._adapter,
            duration_ms=round((time.monotonic() - began) * 1000, 2),
            **fields,
        )
