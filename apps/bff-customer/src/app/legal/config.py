"""Which legal documents exist and where each one's text comes from.

Author: Mehzabeen Malik

Per document, from the environment (slug in capitals, dashes as underscores):

- ``LEGAL_<SLUG>_URL``: where the source reads it (https only). Unset uses the
  default below; a document with no URL is "not available yet".
- ``LEGAL_<SLUG>_SOURCE``: the source for that document, else its built-in
  one (Privacy Notice: ``supplied``, Do Not Sell: ``embed``), else
  ``LEGAL_CONTENT_SOURCE`` (default ``mckesson_web``).
- ``LEGAL_<SLUG>_FILE``: for the ``supplied`` source, a copy of the document
  on disk. Unset uses ``supplied/<slug>.html`` beside this file when present.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from app.logging import get_logger
from shared_api.schemas import LegalDocumentSlugEnum

log = get_logger(__name__)

DEFAULT_SOURCE = "mckesson_web"

_DO_NOT_SELL_FORM = (
    "https://privacyportal.onetrust.com/webform/599133ba-bafa-4e24-8173-6e59b6c96dab/"
    "f081c4ff-0e3b-4d07-a79f-30effc0fc255"
)

# Titles for documents whose source has none (an embedded form).
DEFAULT_TITLES: dict[LegalDocumentSlugEnum, str] = {
    LegalDocumentSlugEnum.terms_of_use: "Terms of Use",
    LegalDocumentSlugEnum.privacy_notice: "Privacy Notice",
    LegalDocumentSlugEnum.do_not_sell: "Do Not Sell My Information",
}

# The documents as McKesson publishes them. Links to these inside any legal text
# are pointed at the portal's own page for that document instead, once the
# portal can show it (it has a source URL).
PUBLISHED_URLS: dict[LegalDocumentSlugEnum, str] = {
    LegalDocumentSlugEnum.terms_of_use: "https://www.mckesson.com/utility/terms-of-use/",
    LegalDocumentSlugEnum.privacy_notice: "https://www.mckesson.com/utility/privacy-notice/",
    LegalDocumentSlugEnum.do_not_sell: _DO_NOT_SELL_FORM,
}

# Where each document is read by default. The Privacy Notice page on McKesson.com
# draws its text in the browser from OneTrust, so it can't be read like the Terms:
# it comes from a copy McKesson supplies (a file in supplied/, or a URL).
# Do Not Sell My Information is OneTrust's request form: it is embedded as is.
_DEFAULT_SOURCE_URLS: dict[LegalDocumentSlugEnum, str | None] = {
    LegalDocumentSlugEnum.terms_of_use: PUBLISHED_URLS[LegalDocumentSlugEnum.terms_of_use],
    LegalDocumentSlugEnum.privacy_notice: None,
    LegalDocumentSlugEnum.do_not_sell: _DO_NOT_SELL_FORM,
}

# A document whose kind fixes its source; others use LEGAL_CONTENT_SOURCE.
_DEFAULT_DOCUMENT_SOURCES: dict[LegalDocumentSlugEnum, str] = {
    LegalDocumentSlugEnum.privacy_notice: "supplied",
    LegalDocumentSlugEnum.do_not_sell: "embed",
}

# Copies of documents McKesson supplies, as supplied/<slug>.html (see its README).
SUPPLIED_DIR = Path(__file__).parent / "supplied"


@dataclass(frozen=True)
class LegalDocumentConfig:
    slug: LegalDocumentSlugEnum
    source: str
    url: str | None
    file: Path | None = None

    @property
    def available(self) -> bool:
        """Whether there is anything to read the document from."""
        return self.url is not None or self.file is not None


def _env_name(slug: LegalDocumentSlugEnum, suffix: str) -> str:
    return f"LEGAL_{slug.value.upper().replace('-', '_')}_{suffix}"


def document_config(slug: LegalDocumentSlugEnum) -> LegalDocumentConfig:
    source = (
        os.getenv(_env_name(slug, "SOURCE"), "").strip()
        or _DEFAULT_DOCUMENT_SOURCES.get(slug)
        or os.getenv("LEGAL_CONTENT_SOURCE", "").strip()
        or DEFAULT_SOURCE
    )
    url: str | None = os.getenv(_env_name(slug, "URL"), "").strip() or _DEFAULT_SOURCE_URLS[slug]
    if url is not None and not url.startswith("https://"):
        log.warning("legal_document_url_rejected", slug=slug.value, reason="not_https")
        url = None
    return LegalDocumentConfig(slug=slug, source=source, url=url, file=_supplied_file(slug))


def _supplied_file(slug: LegalDocumentSlugEnum) -> Path | None:
    configured = os.getenv(_env_name(slug, "FILE"), "").strip()
    path = Path(configured) if configured else SUPPLIED_DIR / f"{slug.value}.html"
    if path.is_file():
        return path
    if configured:
        log.warning("legal_document_file_missing", slug=slug.value)
    return None


def _normalise(url: str) -> str:
    """Compare URLs the way the documents are told apart.

    Scheme, host and path ignore case and a trailing slash; the fragment is
    ignored. The query is kept as it is: a CMS may serve different documents
    from one path (``/doc?id=terms``, ``/doc?id=privacy``).
    """
    parts = urlsplit(url.strip())
    path = parts.path.rstrip("/").lower()
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), path, parts.query, ""))


def portal_paths_by_url() -> dict[str, str]:
    """Published and configured document URLs (normalised) mapped to the portal's page.

    Only documents the portal can show (with a URL or a supplied copy): links to
    any other, such as the Privacy Notice until McKesson's copy is in place, stay
    on McKesson's site.
    """
    paths: dict[str, str] = {}
    for slug in LegalDocumentSlugEnum:
        config = document_config(slug)
        if not config.available:
            continue
        portal_path = f"/legal/{slug.value}"
        for url in (PUBLISHED_URLS.get(slug), config.url):
            if url:
                paths[_normalise(url)] = portal_path
    return paths


def portal_path_for(url: str, paths: dict[str, str]) -> str | None:
    return paths.get(_normalise(url))
