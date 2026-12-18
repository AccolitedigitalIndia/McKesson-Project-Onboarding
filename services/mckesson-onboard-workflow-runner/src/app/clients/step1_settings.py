"""The Step 1 settings (MPL-1081 / MPL-1082), read from case-service for the cases the runner runs.

case-service owns the settings (``GET /step1-settings/current``); the runner is only a client. Every
case evaluation and every lookup asks for them, so the answer is kept in this process for
``STEP1_SETTINGS_CACHE_SECONDS`` (default 10): a saved change reaches the next case within that
long, with no restart and no release.

Asking can never stop a case. One refresh at a time (the others wait for it); if it fails the last
good copy is served (``step1_settings_stale``), and if there never was one the defaults are
(``step1_settings_unavailable``). Both are WARNINGs: case-service being down is its own alert.
``STEP1_SETTINGS_SOURCE=defaults`` makes no call at all (local development and tests).
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from typing import Protocol

import httpx
from mckesson_logging import get_logger
from shared_api.step1_settings import CurrentSettings, Step1Settings, defaults

from app.clients.base import ServiceClient
from app.clients.errors import ServiceUnavailable
from app.errors import ApiError

log = get_logger(__name__)

DEFAULT_CACHE_SECONDS = 10.0


class Step1SettingsSource(Protocol):
    """Where the evaluation and the senders read the settings. ``current`` never raises."""

    async def current(self) -> Step1Settings: ...


class StaticStep1Settings:
    """One fixed document, no call: ``STEP1_SETTINGS_SOURCE=defaults``."""

    def __init__(self, settings: Step1Settings | None = None) -> None:
        self._settings = settings or defaults()

    async def current(self) -> Step1Settings:
        return self._settings


class Step1SettingsClient(ServiceClient):
    """``GET /step1-settings/current`` of case-service, with the in-process cache."""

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
            "step1_settings_current", "GET", "/step1-settings/current"
        )
        return CurrentSettings.model_validate(response.json())

    async def current(self) -> Step1Settings:
        if self._good is not None and self._clock() < self._expires:
            return self._good.settings
        async with self._refreshing:
            # the one that waited finds what the first one fetched
            if self._good is not None and self._clock() < self._expires:
                return self._good.settings
            try:
                fresh = await self.fetch()
            except (ServiceUnavailable, ApiError, ValueError) as exc:
                # not retried before the TTL either: no stampede on a service that is down
                self._expires = self._clock() + self._ttl
                if self._good is not None:
                    log.warning(
                        "step1_settings_stale",
                        version_no=self._good.version_no,
                        error_type=type(exc).__name__,
                    )
                    return self._good.settings
                log.warning("step1_settings_unavailable", error_type=type(exc).__name__)
                return defaults()
            if self._good is None or fresh.version_no != self._good.version_no:
                log.info(
                    "step1_settings_loaded",
                    version_no=fresh.version_no,
                    previous_version_no=self._good.version_no if self._good else None,
                )
            self._good = fresh
            self._expires = self._clock() + self._ttl
            return fresh.settings
