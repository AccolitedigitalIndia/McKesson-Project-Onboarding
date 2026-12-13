"""Read the numbers business users write: `$20,000,000`, `$250K`, `$20M`, `3`."""

from __future__ import annotations

import re

_NUMBER = re.compile(r"^-?\d+(\.\d+)?[kmb]?$")
_SUFFIX = {"k": 1_000.0, "m": 1_000_000.0, "b": 1_000_000_000.0}


def parse_number(text: str) -> float | None:
    """The number in `text`, or None when it is not a plain number (a word, a date, `2 days`)."""
    t = text.strip().lower().replace("$", "").replace(",", "").replace(" ", "")
    if not _NUMBER.match(t):
        return None
    if t[-1] in _SUFFIX:
        return float(t[:-1]) * _SUFFIX[t[-1]]
    return float(t)
