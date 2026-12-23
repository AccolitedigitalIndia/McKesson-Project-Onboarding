"""The onboarding settings (MPL-1081 / MPL-1082), read from case-service for the cases the runner
runs.

case-service owns the settings (``GET /onboarding-settings/current``); the runner is only a client.
Every
case evaluation and every lookup asks for them, so the answer is kept in this process for
``ONBOARDING_SETTINGS_CACHE_SECONDS`` (default 10): a saved change reaches the next case within that
long, with no restart and no release.

One refresh at a time (the others wait for it). If it fails, the last good copy is served
(``onboarding_settings_stale``). If there never was one (a restart while case-service is down),
the runner does NOT decide a case on the built-in defaults, which could pass a field check or run
a lookup an administrator switched off: it raises ``ServiceUnavailable``
(``onboarding_settings_unavailable``). The readers call ``read_settings``, which turns that into
the 503 ``service_unavailable`` outage error (``errors.is_outage``), so the inbox and the outbox
defer the work without counting an attempt and nothing is lost. The failure is remembered for the
cache time, so a service that is down is not called once per request. Both are WARNINGs:
case-service being down is its own alert.
``ONBOARDING_SETTINGS_SOURCE=defaults`` makes no call at all (local development and tests); it is
the only way the built-in defaults are used.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from typing import Protocol

import httpx
from mckesson_logging import get_logger
from shared_api.onboarding_settings import CurrentSettings, OnboardingSettings, defaults

from app.clients.base import ServiceClient
from app.clients.errors import ServiceUnavailable
from app.errors import ApiError

log = get_logger(__name__)

DEFAULT_CACHE_SECONDS = 10.0


class OnboardingSettingsSource(Protocol):
    """Where the evaluation and the senders read the settings.

    ``current`` raises ``ServiceUnavailable`` only when no copy has ever been read."""

    async def current(self) -> OnboardingSettings: ...


async def read_settings(source: OnboardingSettingsSource) -> OnboardingSettings:
    """The current settings, or the 503 ``service_unavailable`` outage error if none was ever read.

    A bare ``ServiceUnavailable`` is not an outage to the inbox and the outbox (``is_outage`` wants
    an ``ApiError``): it would count an attempt each time and dead-letter the work, and a route
    would answer 500. Every reader of the settings source goes through here."""
    try:
        return await source.current()
    except ServiceUnavailable as exc:
        raise exc.to_api_error() from exc


class StaticOnboardingSettings:
    """One fixed document, no call: ``ONBOARDING_SETTINGS_SOURCE=defaults``."""

    def __init__(self, settings: OnboardingSettings | None = None) -> None:
        self._settings = settings or defaults()

    async def current(self) -> OnboardingSettings:
        return self._settings


class OnboardingSettingsClient(ServiceClient):
    """``GET /onboarding-settings/current`` of case-service, with the in-process cache."""

    service = "case-service"

    def __init__(
        self,
        base_url: str,
        token: str,
        http: httpx.AsyncClient | None = None,
        *,
        cache_seconds: float = DEFAULT_CACHE_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__(base_url, token, http)
        self._ttl = cache_seconds
        self._clock = clock
        self._good: CurrentSettings | None = None
        self._expires = 0.0
        self._refreshing = asyncio.Lock()  # single flight: one call at a time

    async def fetch(self) -> CurrentSettings:
        """One call, no cache. Raises ``ServiceUnavailable`` / ``ApiError`` / ``ValueError``."""
        response = await self._call_required(
            "onboarding_settings_current", "GET", "/onboarding-settings/current"
        )
        return CurrentSettings.model_validate(response.json())

    def _unavailable(self) -> ServiceUnavailable:
        return ServiceUnavailable("case-service", "the onboarding settings have not been read yet")

    async def current(self) -> OnboardingSettings:
        if self._clock() < self._expires:
            if self._good is None:
                raise self._unavailable()  # the failure is remembered until the cache time is up
            return self._good.settings
        async with self._refreshing:
            # the one that waited finds what the first one fetched (or the failure it met)
            if self._clock() < self._expires:
                if self._good is None:
                    raise self._unavailable()
                return self._good.settings
            try:
                fresh = await self.fetch()
            except (ServiceUnavailable, ApiError, ValueError) as exc:
                # not retried before the TTL either: no stampede on a service that is down
                self._expires = self._clock() + self._ttl
                if self._good is not None:
                    log.warning(
                        "onboarding_settings_stale",
                        version_no=self._good.version_no,
                        error_type=type(exc).__name__,
                    )
                    return self._good.settings
                log.warning("onboarding_settings_unavailable", error_type=type(exc).__name__)
                raise self._unavailable() from exc
            if self._good is None or fresh.version_no != self._good.version_no:
                log.info(
                    "onboarding_settings_loaded",
                    version_no=fresh.version_no,
                    previous_version_no=self._good.version_no if self._good else None,
                )
            self._good = fresh
            self._expires = self._clock() + self._ttl
            return fresh.settings
