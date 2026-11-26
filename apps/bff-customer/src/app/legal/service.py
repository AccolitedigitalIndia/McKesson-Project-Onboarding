"""Fetches legal documents from their configured source and caches them.

Author: Mehzabeen Malik

Each document is cached in this process for ``LEGAL_CACHE_SECONDS`` (default
one hour). If a refresh fails, the last good copy is served and the failure
logged; with no copy at all the caller gets `LegalContentUnavailable`.
"""

from __future__ import annotations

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


class LegalContentUnavailable(Exception):
    """The document has no source configured, or its source failed and nothing is cached."""


def _ttl_seconds() -> float:
    try:
        return max(0.0, float(os.getenv("LEGAL_CACHE_SECONDS", "3600")))
    except ValueError:
        return 3600.0


def clear_cache() -> None:
    _cache.clear()


async def get_legal_document(slug: LegalDocumentSlugEnum) -> LegalDocument:
    cached = _cache.get(slug)
    if cached and time.monotonic() - cached[0] < _ttl_seconds():
        return cached[1]

    config = document_config(slug)
    if not config.available:
        log.info("legal_document_not_configured", slug=slug.value)
        raise LegalContentUnavailable(slug.value)
    source = SOURCES.get(config.source)
    if source is None:
        log.error("legal_document_source_unknown", slug=slug.value, source=config.source)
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
            return cached[1]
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
    return document
