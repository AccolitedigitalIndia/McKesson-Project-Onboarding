"""Fetches legal documents from their configured source and caches them.

Author: Mehzabeen Malik

Each document is cached in this process for ``LEGAL_CACHE_SECONDS`` (default
one hour). If a refresh fails, or the document's source has gone (a supplied
file removed, a source no longer registered), the last good copy is served and
a warning logged; with no copy at all the caller gets `LegalContentUnavailable`.
After a failed refresh the source is not tried again for ``LEGAL_RETRY_SECONDS``
(default one minute), cached copy or not, so an outage does not make every
request wait on it.
Only one request refreshes a document at a time; the others wait for it and
use its result, so a burst of traffic makes one call to the source.
"""

from __future__ import annotations

import asyncio
import os
import time

from app.legal.config import document_config
from app.legal.sources import (
    EmbedSource,
    LegalContentSource,
    LegalSourceError,
    McKessonWebSource,
    SuppliedSource,
)
from app.logging import get_logger
from shared_api.schemas import LegalDocument, LegalDocumentSlugEnum

log = get_logger(__name__)

# Register new sources (a CMS, a database) here by their `name`.
SOURCES: dict[str, LegalContentSource] = {
    source.name: source for source in (McKessonWebSource(), EmbedSource(), SuppliedSource())
}

_cache: dict[LegalDocumentSlugEnum, tuple[float, LegalDocument]] = {}
# After a failed refresh: when to try the source again (monotonic seconds).
_retry_at: dict[LegalDocumentSlugEnum, float] = {}
# One refresh per document at a time (see get_legal_document).
_refreshing: dict[LegalDocumentSlugEnum, asyncio.Lock] = {}


class LegalContentUnavailable(Exception):
    """The document has no source configured, or its source failed and nothing is cached."""


def _seconds(name: str, default: float) -> float:
    try:
        return max(0.0, float(os.getenv(name, str(default))))
    except ValueError:
        return default


def _ttl_seconds() -> float:
    return _seconds("LEGAL_CACHE_SECONDS", 3600.0)


def _retry_seconds() -> float:
    return _seconds("LEGAL_RETRY_SECONDS", 60.0)


def clear_cache() -> None:
    _cache.clear()
    _retry_at.clear()
    _refreshing.clear()


def _serve_stale(slug: LegalDocumentSlugEnum, document: LegalDocument) -> LegalDocument:
    """The last good copy, without trying the source again for a while."""
    _retry_at[slug] = time.monotonic() + _retry_seconds()
    return document


def _usable_copy(slug: LegalDocumentSlugEnum) -> LegalDocument | None:
    """The cached copy, if it is fresh or a failed refresh is still pausing retries.

    While retries are paused and nothing is cached, the document is unavailable
    without asking the source again.
    """
    cached = _cache.get(slug)
    now = time.monotonic()
    pausing = now < _retry_at.get(slug, 0.0)
    if cached is None:
        if pausing:
            raise LegalContentUnavailable(slug.value)
        return None
    if now - cached[0] < _ttl_seconds() or pausing:
        return cached[1]
    return None


async def get_legal_document(slug: LegalDocumentSlugEnum) -> LegalDocument:
    ready = _usable_copy(slug)
    if ready is not None:
        return ready
    async with _refreshing.setdefault(slug, asyncio.Lock()):
        # Another request may have refreshed it while this one waited.
        ready = _usable_copy(slug)
        if ready is not None:
            return ready
        return await _refresh(slug)


async def _refresh(slug: LegalDocumentSlugEnum) -> LegalDocument:
    cached = _cache.get(slug)
    config = document_config(slug)
    if not config.available:
        if cached:
            log.warning("legal_document_source_missing", slug=slug.value, serving_stale=True)
            return _serve_stale(slug, cached[1])
        log.info("legal_document_not_configured", slug=slug.value)
        raise LegalContentUnavailable(slug.value)
    source = SOURCES.get(config.source)
    if source is None:
        log.error(
            "legal_document_source_unknown",
            slug=slug.value,
            source=config.source,
            serving_stale=cached is not None,
        )
        if cached:
            return _serve_stale(slug, cached[1])
        raise LegalContentUnavailable(slug.value)

    started = time.perf_counter()
    try:
        document = await source.fetch(config)
    except LegalSourceError as e:
        duration_ms = round((time.perf_counter() - started) * 1000)
        log.warning(
            "legal_document_fetch_failed",
            slug=slug.value,
            source=source.name,
            reason=e.reason,
            duration_ms=duration_ms,
            outcome="error",
            serving_stale=cached is not None,
        )
        if cached:
            return _serve_stale(slug, cached[1])
        # Nothing to fall back on: still pause, so an outage costs one wait.
        _retry_at[slug] = time.monotonic() + _retry_seconds()
        raise LegalContentUnavailable(slug.value) from e

    log.info(
        "legal_document_fetched",
        slug=slug.value,
        source=source.name,
        sections=len(document.sections),
        duration_ms=round((time.perf_counter() - started) * 1000),
        outcome="ok",
    )
    _cache[slug] = (time.monotonic(), document)
    _retry_at.pop(slug, None)
    return document
