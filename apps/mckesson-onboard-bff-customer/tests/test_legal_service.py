"""Legal document configuration, caching and failure handling (app.legal).

Author: Mehzabeen Malik
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from pathlib import Path

import pytest
from app.legal import config as config_module
from app.legal import service
from app.legal.config import (
    LegalDocumentConfig,
    document_config,
    portal_path_for,
    portal_paths_by_url,
)
from app.legal.service import LegalContentUnavailable, get_legal_document
from app.legal.sources import LegalSourceError
from shared_api.schemas import LegalDocument, LegalDocumentSlugEnum, LegalSection

TERMS = LegalDocumentSlugEnum.terms_of_use


class FakeSource:
    name = "fake"

    def __init__(self) -> None:
        self.calls = 0
        self.fail = False

    async def fetch(self, config: LegalDocumentConfig) -> LegalDocument:
        self.calls += 1
        await asyncio.sleep(0.01)  # a real source takes a while
        if self.fail:
            raise LegalSourceError("timeout")
        return LegalDocument(
            slug=config.slug,
            title=f"Title {self.calls}",
            sections=[LegalSection(heading="1. A", html="<p>Text</p>")],
        )


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeSource]:
    source = FakeSource()
    monkeypatch.setitem(service.SOURCES, "fake", source)
    monkeypatch.setenv("LEGAL_CONTENT_SOURCE", "fake")
    service.clear_cache()
    yield source
    service.clear_cache()


def test_defaults() -> None:
    terms = document_config(TERMS)
    assert terms.source == "mckesson_web"
    assert terms.url == "https://www.mckesson.com/utility/terms-of-use/"
    # The Privacy Notice text is drawn in the browser by OneTrust: it comes from a
    # copy McKesson supplies, and there is none yet.
    privacy = document_config(LegalDocumentSlugEnum.privacy_notice)
    assert (privacy.source, privacy.url, privacy.file, privacy.available) == (
        "supplied",
        None,
        None,
        False,
    )
    # Do Not Sell is OneTrust's request form, embedded, whatever LEGAL_CONTENT_SOURCE says.
    do_not_sell = document_config(LegalDocumentSlugEnum.do_not_sell)
    assert do_not_sell.source == "embed"
    assert do_not_sell.url is not None
    assert do_not_sell.url.startswith("https://privacyportal.onetrust.com/webform/")


def test_document_sources_win_over_the_global_one(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LEGAL_CONTENT_SOURCE", "cms")
    assert document_config(TERMS).source == "cms"
    assert document_config(LegalDocumentSlugEnum.do_not_sell).source == "embed"
    monkeypatch.setenv("LEGAL_DO_NOT_SELL_SOURCE", "cms")
    assert document_config(LegalDocumentSlugEnum.do_not_sell).source == "cms"


def test_environment_overrides_per_document(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LEGAL_PRIVACY_NOTICE_URL", "https://cms.example.com/privacy")
    monkeypatch.setenv("LEGAL_PRIVACY_NOTICE_SOURCE", "cms")
    config = document_config(LegalDocumentSlugEnum.privacy_notice)
    assert (config.source, config.url) == ("cms", "https://cms.example.com/privacy")


def test_rejects_non_https_urls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LEGAL_TERMS_OF_USE_URL", "http://www.mckesson.com/terms")
    assert document_config(TERMS).url is None


async def test_caches_documents(fake: FakeSource) -> None:
    first = await get_legal_document(TERMS)
    second = await get_legal_document(TERMS)
    assert first is second
    assert fake.calls == 1


async def test_refetches_after_the_cache_expires(
    fake: FakeSource, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LEGAL_CACHE_SECONDS", "0")
    await get_legal_document(TERMS)
    assert (await get_legal_document(TERMS)).title == "Title 2"


async def test_serves_the_last_good_copy_when_a_refresh_fails(
    fake: FakeSource, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LEGAL_CACHE_SECONDS", "0")
    good = await get_legal_document(TERMS)
    fake.fail = True
    assert await get_legal_document(TERMS) is good


async def test_unavailable_when_the_source_fails_with_nothing_cached(fake: FakeSource) -> None:
    fake.fail = True
    with pytest.raises(LegalContentUnavailable):
        await get_legal_document(TERMS)


async def test_unavailable_without_a_url_or_a_known_source(
    fake: FakeSource, monkeypatch: pytest.MonkeyPatch
) -> None:
    with pytest.raises(LegalContentUnavailable):
        await get_legal_document(LegalDocumentSlugEnum.privacy_notice)
    monkeypatch.setenv("LEGAL_CONTENT_SOURCE", "nope")
    with pytest.raises(LegalContentUnavailable):
        await get_legal_document(TERMS)
    assert fake.calls == 0


def test_finds_a_copy_dropped_in_the_supplied_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "privacy-notice.html").write_text("<p>Notice</p>", encoding="utf-8")
    monkeypatch.setattr(config_module, "SUPPLIED_DIR", tmp_path)
    privacy = document_config(LegalDocumentSlugEnum.privacy_notice)
    assert privacy.file == tmp_path / "privacy-notice.html"
    assert privacy.available


async def test_serves_the_last_good_copy_when_the_source_goes_missing(
    fake: FakeSource, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LEGAL_CACHE_SECONDS", "0")
    good = await get_legal_document(TERMS)
    # The document's source goes away (e.g. a supplied file is removed).
    gone = LegalDocumentConfig(slug=TERMS, source="fake", url=None, file=None)
    monkeypatch.setattr(service, "document_config", lambda slug: gone)
    assert await get_legal_document(TERMS) is good
    assert fake.calls == 1


async def test_serves_the_last_good_copy_when_the_source_is_unknown(
    fake: FakeSource, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LEGAL_CACHE_SECONDS", "0")
    good = await get_legal_document(TERMS)
    monkeypatch.setenv("LEGAL_CONTENT_SOURCE", "no-longer-registered")
    assert await get_legal_document(TERMS) is good


async def test_waits_before_retrying_a_failed_source(
    fake: FakeSource, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LEGAL_CACHE_SECONDS", "0")
    monkeypatch.setenv("LEGAL_RETRY_SECONDS", "60")
    good = await get_legal_document(TERMS)
    fake.fail = True
    assert await get_legal_document(TERMS) is good
    calls = fake.calls
    # During the pause, the cached copy is served without calling the source.
    for _ in range(3):
        assert await get_legal_document(TERMS) is good
    assert fake.calls == calls
    # Once the pause is over, the source is tried again, and a success ends it.
    monkeypatch.setitem(service._retry_at, TERMS, 0.0)
    fake.fail = False
    assert (await get_legal_document(TERMS)).title == f"Title {calls + 1}"
    assert TERMS not in service._retry_at


async def test_a_burst_of_requests_makes_one_call_to_the_source(fake: FakeSource) -> None:
    documents = await asyncio.gather(*(get_legal_document(TERMS) for _ in range(10)))
    assert fake.calls == 1
    assert all(doc is documents[0] for doc in documents)


async def test_a_burst_during_an_outage_makes_one_call_too(
    fake: FakeSource, monkeypatch: pytest.MonkeyPatch
) -> None:
    good = await get_legal_document(TERMS)
    # Expired whatever the clock says. time.monotonic() counts from boot, so 0.0 looks fresh
    # on a machine that has been up less than the cache TTL (CI runners often have).
    monkeypatch.setitem(service._cache, TERMS, (float("-inf"), good))
    fake.fail = True
    documents = await asyncio.gather(*(get_legal_document(TERMS) for _ in range(10)))
    assert fake.calls == 2  # the first fetch, then one failed refresh
    assert all(doc is good for doc in documents)


async def test_pauses_retries_even_with_nothing_cached(
    fake: FakeSource, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LEGAL_RETRY_SECONDS", "60")
    fake.fail = True
    with pytest.raises(LegalContentUnavailable):
        await get_legal_document(TERMS)
    assert fake.calls == 1
    # During the pause: unavailable at once, without calling the source again,
    # also for a burst of requests.
    results = await asyncio.gather(
        *(get_legal_document(TERMS) for _ in range(5)), return_exceptions=True
    )
    assert all(isinstance(r, LegalContentUnavailable) for r in results)
    assert fake.calls == 1
    # After the pause the source is tried again, and a success is served.
    monkeypatch.setitem(service._retry_at, TERMS, 0.0)
    fake.fail = False
    assert (await get_legal_document(TERMS)).title == "Title 2"


def test_links_tell_documents_apart_by_query(monkeypatch: pytest.MonkeyPatch) -> None:
    # A CMS serving both documents from one path, told apart by the query.
    monkeypatch.setenv("LEGAL_TERMS_OF_USE_URL", "https://cms.example.com/doc?id=terms")
    monkeypatch.setenv("LEGAL_PRIVACY_NOTICE_URL", "https://cms.example.com/doc?id=privacy")
    paths = portal_paths_by_url()
    assert portal_path_for("https://cms.example.com/doc?id=terms", paths) == "/legal/terms-of-use"
    assert (
        portal_path_for("https://cms.example.com/doc?id=privacy", paths) == "/legal/privacy-notice"
    )
    # Not a document the portal shows: stays a link to that site.
    assert portal_path_for("https://cms.example.com/doc", paths) is None
    assert portal_path_for("https://cms.example.com/doc?id=other", paths) is None


def test_links_ignore_case_trailing_slash_and_fragment() -> None:
    paths = portal_paths_by_url()
    for url in (
        "https://www.mckesson.com/utility/terms-of-use/",
        "https://www.mckesson.com/utility/terms-of-use",
        "HTTPS://WWW.McKesson.com/Utility/Terms-of-Use/#section-3",
    ):
        assert portal_path_for(url, paths) == "/legal/terms-of-use", url
