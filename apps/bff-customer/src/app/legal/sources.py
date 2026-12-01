"""Content sources for legal documents.

Author: Mehzabeen Malik

A source turns a document's configuration into a `LegalDocument`: a title,
the "last updated" date and sanitised sections. To read the documents from a
CMS or a database, add a class with the same `name` / `fetch` shape and
register it in `service.SOURCES`; nothing else changes.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Iterator
from typing import Protocol
from urllib.parse import urljoin, urlparse

import httpx
from app.legal.config import (
    DEFAULT_TITLES,
    PUBLISHED_URLS,
    LegalDocumentConfig,
    portal_path_for,
    portal_paths_by_url,
)
from app.legal.sanitize import sanitize_fragment
from bs4 import BeautifulSoup
from bs4.element import NavigableString, Tag
from shared_api.schemas import LegalDocument, LegalSection


class LegalSourceError(Exception):
    """A source could not produce the document.

    `reason` is a short, log-safe code (no URLs, no upstream text).
    """

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class LegalContentSource(Protocol):
    name: str

    async def fetch(self, config: LegalDocumentConfig) -> LegalDocument: ...


_USER_AGENT = "McKesson-OnBoard-Portal/1.0 (legal pages)"
_MAX_BYTES = 2_000_000
_LAST_UPDATED = re.compile(
    r"^\s*(?:last\s+(?:updated|revised)|effective(?:\s+date)?)\s*:?\s*(.+?)\s*$", re.IGNORECASE
)
_BLOCKS = {"p", "ul", "ol", "table", "center", "h2", "h3", "h4", "h5", "h6", "blockquote"}
_CONTAINERS = {"div", "section", "article", "main", "body", "html"}
_HEADINGS = {"h2", "h3", "h4", "h5", "h6"}
_EMPHASIS = {"strong", "b"}


class McKessonWebSource:
    """Reads a page on www.mckesson.com: its h1 and its rich-text block.

    McKesson's legal pages are one ``div.rich-text`` of paragraphs. A paragraph
    that is only bold text is a section heading; "Last Updated: <date>" near the
    top is the date.
    """

    name = "mckesson_web"

    def __init__(self, timeout: float = 10.0, transport: httpx.AsyncBaseTransport | None = None):
        self._timeout = timeout
        self._transport = transport

    async def fetch(self, config: LegalDocumentConfig) -> LegalDocument:
        if config.url is None:
            raise LegalSourceError("not_configured")
        html, final_url = await _fetch_html(config.url, self._timeout, self._transport)
        return parse_mckesson_page(html, final_url, config)


class EmbedSource:
    """A document that is a page to embed, not text: OneTrust's request form.

    Nothing is fetched: the portal shows the configured page in a frame on the
    legal page template, and the page itself talks to its own service.
    """

    name = "embed"

    async def fetch(self, config: LegalDocumentConfig) -> LegalDocument:
        if config.url is None:
            raise LegalSourceError("not_configured")
        return LegalDocument(
            slug=config.slug,
            title=DEFAULT_TITLES[config.slug],
            sections=[],
            embed_url=config.url,
        )


class SuppliedSource:
    """A copy of the document that McKesson supplies, as HTML.

    For a document whose McKesson.com page can't be read like the Terms (the
    Privacy Notice is drawn in the browser by OneTrust). The copy is a file
    (``supplied/<slug>.html`` in this package, or ``LEGAL_<DOC>_FILE``), else a
    URL where McKesson publishes it (``LEGAL_<DOC>_URL``: a CMS entry, an HTML
    export). A whole page or a fragment both work: the text is the page's
    rich-text block, ``<main>``, ``<article>`` or ``<body>``, in that order.
    """

    name = "supplied"

    def __init__(self, timeout: float = 10.0, transport: httpx.AsyncBaseTransport | None = None):
        self._timeout = timeout
        self._transport = transport

    async def fetch(self, config: LegalDocumentConfig) -> LegalDocument:
        # Relative links in a copy resolve against where McKesson publishes it.
        base_url = config.url or PUBLISHED_URLS.get(config.slug) or "https://www.mckesson.com/"
        if config.file is not None:
            try:
                data = await asyncio.to_thread(config.file.read_bytes)
            except OSError as e:
                raise LegalSourceError("file_unreadable") from e
            if len(data) > _MAX_BYTES:
                raise LegalSourceError("too_large")
            return parse_legal_html(data.decode("utf-8", errors="replace"), base_url, config)
        if config.url is not None:
            html, final_url = await _fetch_html(config.url, self._timeout, self._transport)
            return parse_legal_html(html, final_url, config)
        raise LegalSourceError("not_configured")


async def _fetch_html(
    url: str, timeout: float, transport: httpx.AsyncBaseTransport | None
) -> tuple[str, str]:
    """GET an https page: its text and final URL, or a `LegalSourceError`."""
    try:
        async with httpx.AsyncClient(
            timeout=timeout,
            follow_redirects=True,
            headers={"User-Agent": _USER_AGENT, "Accept": "text/html"},
            transport=transport,
        ) as client:
            response = await client.get(url)
    except httpx.TimeoutException as e:
        raise LegalSourceError("timeout") from e
    except httpx.HTTPError as e:
        raise LegalSourceError("request_failed") from e
    if response.status_code != 200:
        raise LegalSourceError(f"http_{response.status_code}")
    if response.url.scheme != "https":
        raise LegalSourceError("redirected_off_https")
    if len(response.content) > _MAX_BYTES:
        raise LegalSourceError("too_large")
    return response.text, str(response.url)


def parse_mckesson_page(html: str, page_url: str, config: LegalDocumentConfig) -> LegalDocument:
    """A McKesson.com legal page: its h1 and its ``div.rich-text`` block, both required."""
    soup = BeautifulSoup(html, "html.parser")
    body = soup.select_one("div.rich-text")
    if body is None:
        raise LegalSourceError("no_content")
    h1 = soup.find("h1")
    title = _text(h1) if h1 else ""
    if not title:
        raise LegalSourceError("no_title")
    return _document(soup, body, page_url, config, title)


def parse_legal_html(html: str, page_url: str, config: LegalDocumentConfig) -> LegalDocument:
    """Any HTML copy of a legal document: a whole page or a fragment.

    The title is the h1 (left out of the text), else the page's <title>, else
    the document's usual title.
    """
    soup = BeautifulSoup(html, "html.parser")
    body = (
        soup.select_one("div.rich-text")
        or soup.find("main")
        or soup.find("article")
        or soup.find("body")
        or soup
    )
    h1 = soup.find("h1")
    title = _text(h1) if h1 else ""
    if h1 is not None:
        h1.decompose()
    if not title and soup.title is not None:
        title = _text(soup.title).split("|", 1)[0].strip()
    return _document(soup, body, page_url, config, title or DEFAULT_TITLES[config.slug])


def _text(node: Tag) -> str:
    return " ".join(node.get_text(" ", strip=True).split())


def _document(
    soup: BeautifulSoup, body: Tag, page_url: str, config: LegalDocumentConfig, title: str
) -> LegalDocument:
    _prepare_links(body, page_url)

    last_updated: str | None = None
    sections: list[tuple[str | None, list[str]]] = []
    for block in _blocks(body):
        text = _text(block)
        if not text:
            continue
        if last_updated is None and not sections and (match := _LAST_UPDATED.match(text)):
            last_updated = match.group(1)
            continue
        if _is_heading(block, text):
            sections.append((text, []))
            continue
        if not sections:
            sections.append((None, []))
        if block.name in ("center", "blockquote"):
            block.name = "p"
        sections[-1][1].append(str(block))

    result = [
        LegalSection(heading=heading, html=sanitize_fragment("".join(parts)))
        for heading, parts in sections
    ]
    result = [s for s in result if s.html or s.heading]
    if not any(s.html for s in result):
        raise LegalSourceError("no_content")
    return LegalDocument(slug=config.slug, title=title, last_updated=last_updated, sections=result)


def _blocks(node: Tag) -> Iterator[Tag]:
    """The block elements in document order, looking inside wrapper divs."""
    for child in node.children:
        if isinstance(child, Tag):
            if child.name in _CONTAINERS:
                yield from _blocks(child)
            elif child.name in _BLOCKS:
                yield child
        elif isinstance(child, NavigableString) and child.strip():
            paragraph = Tag(name="p")
            paragraph.string = str(child).strip()
            yield paragraph


def _is_heading(block: Tag, text: str) -> bool:
    if block.name in _HEADINGS:
        return True
    if block.name != "p" or len(text) > 200:
        return False
    content = [c for c in block.children if not (isinstance(c, NavigableString) and not c.strip())]
    return len(content) == 1 and isinstance(content[0], Tag) and content[0].name in _EMPHASIS


def _prepare_links(body: Tag, page_url: str) -> None:
    """Absolute URLs; links to a portal document go to its page; others open a new tab."""
    paths = portal_paths_by_url()
    for link in body.find_all("a"):
        href = str(link.get("href") or "").strip()
        if not href or href.startswith("#"):
            link.unwrap()  # an anchor on the source page, meaningless here
            continue
        absolute = urljoin(page_url, href)
        portal_path = portal_path_for(absolute, paths)
        if portal_path:
            link["href"] = portal_path
            del link["target"]
        else:
            link["href"] = absolute
            if urlparse(absolute).scheme in ("https", "http"):
                link["target"] = "_blank"
