"""Read-only, cached client for the fact catalog.

The catalog is a shared contract: this service only reads it. It comes from
fact-catalog-service (`GET /catalog`: `{"facts": [{"name": ...}], "outcomes": [...]}`, an entry of
kind "both" is in both lists); `CATALOG_URL` points there. Responses are cached for
`CATALOG_CACHE_TTL_SECONDS`; if a refresh fails, the last good copy is used (a stale
catalog is better than refusing every decision), and only a cold start fails.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable

import httpx

from app.config import Settings
from app.errors import UnknownFacts, UpstreamUnavailable
from app.logging import get_logger

log = get_logger(__name__)


class CatalogClient:
    def __init__(
        self,
        settings: Settings,
        http: httpx.AsyncClient,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._url = settings.catalog_url
        self._actor = settings.upstream_actor
        self._ttl = settings.catalog_cache_ttl_seconds
        self._http = http
        self._clock = clock
        self._facts: frozenset[str] | None = None
        self._loaded_at = 0.0

    async def fact_names(self) -> frozenset[str]:
        now = self._clock()
        if self._facts is not None and now - self._loaded_at < self._ttl:
            return self._facts
        try:
            resp = await self._http.get(self._url, headers={"X-Actor": self._actor})
            if resp.status_code != 200:
                raise httpx.HTTPStatusError("catalog error", request=resp.request, response=resp)
            body = resp.json()
            # Outcomes count too: a rule can read another rule's outcome as an input
            # (e.g. dea-registration uses controlled_substances_allowed).
            facts = frozenset(str(f["name"]) for f in [*body["facts"], *body.get("outcomes", [])])
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            log.warning("catalog_refresh_failed", error_type=type(exc).__name__)
            if self._facts is not None:
                return self._facts  # keep serving the last good copy
            raise UpstreamUnavailable("The fact catalog is not reachable.") from exc
        self._facts, self._loaded_at = facts, now
        return facts

    async def require_known(self, names: Iterable[str]) -> None:
        """Reject any fact the catalog does not define."""
        known = await self.fact_names()
        unknown = sorted(set(names) - known)
        if unknown:
            raise UnknownFacts(
                "These facts are not in the fact catalog: " + ", ".join(unknown) + ".",
                unknown_facts=unknown,
            )
