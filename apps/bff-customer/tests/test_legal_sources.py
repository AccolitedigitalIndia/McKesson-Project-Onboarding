"""McKesson.com legal page parsing, sanitising and fetching (app.legal).

Author: Mehzabeen Malik
"""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from app.legal.config import document_config
from app.legal.sanitize import sanitize_fragment
from app.legal.sources import (
    EmbedSource,
    LegalSourceError,
    McKessonWebSource,
    SuppliedSource,
    parse_legal_html,
    parse_mckesson_page,
)
from shared_api.schemas import LegalDocumentSlugEnum

PAGE_URL = "https://www.mckesson.com/utility/terms-of-use/"
TERMS = document_config(LegalDocumentSlugEnum.terms_of_use)

FORM = (
    "https://privacyportal.onetrust.com/webform/599133ba-bafa-4e24-8173-6e59b6c96dab/"
    "f081c4ff-0e3b-4d07-a79f-30effc0fc255"
)

PAGE = f"""
<html><body>
<nav><a href="/">Home</a></nav>
<h1> McKesson Website
  Terms of Use </h1>
<div class="rich-text --dtm"><div>
  <p>&nbsp;</p>
  <center><em>Last Updated: May 12, 2023</em></center>
  <p>&nbsp;</p>
  <p><strong>1. Introduction and Acceptance</strong></p>
  <p>Read the <a href="/utility/privacy-notice/" title="Privacy">PRIVACY NOTICE</a>, the
     <a href="{FORM}">form</a> and
     visit <a href="https://www.example.com/x">example</a>, <a href="#top">top</a>.</p>
  <div><p>Inside a wrapper <strong>with bold</strong>.</p></div>
  <p><strong>2. Access</strong></p>
  <ul><li>One</li><li onclick="steal()">Two<script>steal()</script></li></ul>
  <p><img src="x" onerror="steal()"><a href="javascript:steal()">bad</a></p>
</div></div>
<footer>Footer text</footer>
</body></html>
"""


def test_parses_title_date_and_sections() -> None:
    doc = parse_mckesson_page(PAGE, PAGE_URL, TERMS)
    assert doc.slug == LegalDocumentSlugEnum.terms_of_use
    assert doc.title == "McKesson Website Terms of Use"
    assert doc.last_updated == "May 12, 2023"
    assert [s.heading for s in doc.sections] == ["1. Introduction and Acceptance", "2. Access"]
    assert "Inside a wrapper <strong>with bold</strong>." in doc.sections[0].html
    assert "Footer text" not in "".join(s.html for s in doc.sections)


def test_points_links_at_portal_pages_and_opens_others_in_a_new_tab() -> None:
    html = parse_mckesson_page(PAGE, PAGE_URL, TERMS).sections[0].html
    assert 'href="/legal/do-not-sell"' in html
    # The Privacy Notice has no source yet: its links stay on McKesson's site.
    assert 'href="https://www.mckesson.com/utility/privacy-notice/" target="_blank"' in html
    assert 'href="https://www.example.com/x" target="_blank"' in html
    assert 'rel="noopener noreferrer"' in html
    # An in-page anchor of the source page is kept as text only.
    assert "top" in html and "#top" not in html


def test_strips_everything_outside_the_allow_list() -> None:
    html = parse_mckesson_page(PAGE, PAGE_URL, TERMS).sections[1].html
    for unsafe in ("script", "onclick", "onerror", "<img", "javascript:", "steal"):
        assert unsafe not in html
    assert "<ul><li>One</li><li>Two</li></ul>" in html


def test_sanitize_keeps_only_blank_targets() -> None:
    assert 'target="_top"' not in sanitize_fragment('<a href="https://a.b" target="_top">x</a>')


def test_text_before_the_first_heading_gets_a_section_without_one() -> None:
    page = '<h1>T</h1><div class="rich-text"><p>Intro</p><p><b>Part</b></p><p>Body</p></div>'
    doc = parse_mckesson_page(page, PAGE_URL, TERMS)
    assert [s.heading for s in doc.sections] == [None, "Part"]
    assert doc.last_updated is None


@pytest.mark.parametrize(
    ("page", "reason"),
    [
        ("<h1>T</h1><div>No rich text</div>", "no_content"),
        ('<h1>T</h1><div class="rich-text"><p>&nbsp;</p></div>', "no_content"),
        ('<div class="rich-text"><p>Text</p></div>', "no_title"),
    ],
)
def test_rejects_pages_without_content(page: str, reason: str) -> None:
    with pytest.raises(LegalSourceError) as error:
        parse_mckesson_page(page, PAGE_URL, TERMS)
    assert error.value.reason == reason


async def test_fetches_the_page() -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, text=PAGE))
    doc = await McKessonWebSource(transport=transport).fetch(TERMS)
    assert doc.title == "McKesson Website Terms of Use"


@pytest.mark.parametrize(
    ("handler", "reason"),
    [
        (lambda request: httpx.Response(503), "http_503"),
        (lambda request: httpx.Response(200, text="x" * 2_000_001), "too_large"),
    ],
)
async def test_fetch_failures_have_a_reason(handler, reason: str) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(LegalSourceError) as error:
        await McKessonWebSource(transport=httpx.MockTransport(handler)).fetch(TERMS)
    assert error.value.reason == reason


async def test_network_errors_have_a_reason() -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    with pytest.raises(LegalSourceError) as error:
        await McKessonWebSource(transport=httpx.MockTransport(fail)).fetch(TERMS)
    assert error.value.reason == "request_failed"


async def test_embed_source_returns_the_page_to_embed() -> None:
    config = document_config(LegalDocumentSlugEnum.do_not_sell)
    doc = await EmbedSource().fetch(config)
    assert doc.title == "Do Not Sell My Information"
    assert doc.sections == []
    assert doc.embed_url == config.url


async def test_embed_source_needs_a_url() -> None:
    config = document_config(LegalDocumentSlugEnum.privacy_notice)
    with pytest.raises(LegalSourceError) as error:
        await EmbedSource().fetch(config)
    assert error.value.reason == "not_configured"


def test_links_follow_a_document_once_it_has_a_source(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LEGAL_PRIVACY_NOTICE_URL", "https://cms.example.com/privacy")
    html = parse_mckesson_page(PAGE, PAGE_URL, TERMS).sections[0].html
    assert 'href="/legal/privacy-notice"' in html


PRIVACY = document_config(LegalDocumentSlugEnum.privacy_notice)

SUPPLIED = """
<html><head><title>Privacy Notice | McKesson</title></head><body>
<header><nav><a href="/">Home</a></nav></header>
<main>
  <h1>McKesson Privacy Notice</h1>
  <p>Effective Date: January 1, 2026</p>
  <p>Intro before any heading.</p>
  <h2>Information We Collect</h2>
  <table><thead><tr><th colspan="2">Category</th><th style="x">Examples</th></tr></thead>
    <tbody><tr><td rowspan="999">Identifiers</td><td onclick="x()">Name</td></tr></tbody></table>
  <h3>Your Rights</h3>
  <p>See the <a href="/utility/terms-of-use/">Terms of Use</a>.</p>
</main>
<footer>Footer</footer>
</body></html>
"""


def test_reads_any_html_copy() -> None:
    doc = parse_legal_html(SUPPLIED, "https://www.mckesson.com/utility/privacy-notice/", PRIVACY)
    assert doc.title == "McKesson Privacy Notice"
    assert doc.last_updated == "January 1, 2026"
    assert [s.heading for s in doc.sections] == [None, "Information We Collect", "Your Rights"]
    assert "Home" not in doc.sections[0].html and "Footer" not in doc.sections[-1].html
    assert 'href="/legal/terms-of-use"' in doc.sections[2].html


def test_keeps_tables_with_only_sane_spans() -> None:
    table = parse_legal_html(SUPPLIED, PAGE_URL, PRIVACY).sections[1].html
    assert '<th colspan="2">Category</th><th>Examples</th>' in table
    assert "<td>Identifiers</td>" in table  # rowspan 999 dropped
    assert "onclick" not in table and "style" not in table


@pytest.mark.parametrize(
    ("html", "title"),
    [
        (
            "<html><head><title>Privacy Notice | McKesson</title></head><p>Text</p></html>",
            "Privacy Notice",
        ),
        ("<p>Just the notice.</p>", "Privacy Notice"),
    ],
)
def test_title_falls_back_to_the_page_title_then_the_usual_one(html: str, title: str) -> None:
    assert parse_legal_html(html, PAGE_URL, PRIVACY).title == title


async def test_supplied_source_reads_a_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = tmp_path / "privacy.html"
    copy.write_text(SUPPLIED, encoding="utf-8")
    monkeypatch.setenv("LEGAL_PRIVACY_NOTICE_FILE", str(copy))
    config = document_config(LegalDocumentSlugEnum.privacy_notice)
    assert config.source == "supplied" and config.file == copy
    doc = await SuppliedSource().fetch(config)
    assert doc.title == "McKesson Privacy Notice"


async def test_supplied_source_reads_a_url(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LEGAL_PRIVACY_NOTICE_URL", "https://cms.example.com/privacy")
    transport = httpx.MockTransport(lambda request: httpx.Response(200, text=SUPPLIED))
    config = document_config(LegalDocumentSlugEnum.privacy_notice)
    doc = await SuppliedSource(transport=transport).fetch(config)
    assert doc.last_updated == "January 1, 2026"


async def test_supplied_source_without_a_copy() -> None:
    with pytest.raises(LegalSourceError) as error:
        await SuppliedSource().fetch(PRIVACY)
    assert error.value.reason == "not_configured"


# The filter must never throw: nh3 would swallow the error and pytest reports it
# as an unraisable-exception warning, which this turns into a failure.
@pytest.mark.filterwarnings("error::pytest.PytestUnraisableExceptionWarning")
@pytest.mark.parametrize(
    ("value", "kept"),
    [
        ("2", True),
        ("50", True),
        ("51", False),
        ("0", False),
        ("02", False),
        ("²", False),
        ("٣", False),
        ("9" * 30, False),
        ("12x", False),
        ("", False),
    ],
)
def test_spans_keep_only_ascii_1_to_50(value: str, kept: bool) -> None:
    html = sanitize_fragment(f'<table><tr><td colspan="{value}">x</td></tr></table>')
    assert ('colspan="' in html) is kept
    if kept:
        assert f'colspan="{value}"' in html
