"""Allow-list sanitising for legal text from any source.

Author: Mehzabeen Malik

Only simple text markup survives: paragraphs, line breaks, emphasis, lists,
tables (``colspan`` / ``rowspan`` only) and links (``href``, plus
``target="_blank"`` set by the source). Everything
else (scripts, styles, event handlers, images, iframes) is removed, and links
keep only https, http, mailto and tel URLs.
"""

from __future__ import annotations

import re

import nh3

ALLOWED_TAGS = {
    *("p", "br", "strong", "b", "em", "i", "u", "a", "ul", "ol", "li"),
    *("table", "caption", "thead", "tbody", "tfoot", "tr", "th", "td"),
}
_SPAN = {"colspan", "rowspan"}
_ALLOWED_ATTRIBUTES = {"a": {"href", "target"}, "th": _SPAN, "td": _SPAN}
_URL_SCHEMES = {"https", "http", "mailto", "tel"}
# A span is 1 to 50 in ASCII digits. Checked as text first, so nothing like
# "²", "٣" or a 30-digit number ever reaches int() or the output.
_SPAN_VALUE = re.compile(r"[1-9][0-9]?")


def _keep_attribute(tag: str, attribute: str, value: str) -> str | None:
    if tag == "a" and attribute == "target":
        return value if value == "_blank" else None
    if attribute in _SPAN:
        return value if _SPAN_VALUE.fullmatch(value) and int(value) <= 50 else None
    return value


def sanitize_fragment(html: str) -> str:
    return nh3.clean(
        html,
        tags=ALLOWED_TAGS,
        attributes=_ALLOWED_ATTRIBUTES,
        url_schemes=_URL_SCHEMES,
        attribute_filter=_keep_attribute,
        link_rel="noopener noreferrer",
        strip_comments=True,
    ).strip()
