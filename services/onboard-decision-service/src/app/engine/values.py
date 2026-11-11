"""Turning the text of a rule value (`$300,000`, `yes`, `3`) and a fact into comparable values."""

from __future__ import annotations

import re
from typing import Any

from app.engine.base import EvaluationError

_TRUE = frozenset({"yes", "true"})
_FALSE = frozenset({"no", "false"})
_NUMBER_RE = re.compile(r"^\$?\s*(-?\d[\d,]*(?:\.\d+)?)\s*([kKmMbB]?)$")
_SUFFIX = {"": 1, "k": 1_000, "m": 1_000_000, "b": 1_000_000_000}


def as_bool(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        low = value.strip().lower()
        if low in _TRUE:
            return True
        if low in _FALSE:
            return False
    return None


def as_number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        m = _NUMBER_RE.match(value.strip())
        if m:
            return float(m.group(1).replace(",", "")) * _SUFFIX[m.group(2).lower()]
    return None


def _norm(value: Any) -> str:
    return re.sub(r"[\s_]+", " ", str(value).strip().casefold())


def equals(fact: Any, operand: str) -> bool:
    """`fact is operand`: booleans, then numbers, then case-insensitive text."""
    want_bool = as_bool(operand)
    if want_bool is not None:
        got_bool = as_bool(fact)
        if got_bool is not None:
            return got_bool == want_bool
    want_num, got_num = as_number(operand), as_number(fact)
    if want_num is not None and got_num is not None:
        return want_num == got_num
    return _norm(fact) == _norm(operand)


def compare(fact: Any, operand: str, op: str) -> bool:
    """Ordering operators. Both sides must be numbers; otherwise it is an error, not a guess."""
    got, want = as_number(fact), as_number(operand)
    if got is None or want is None:
        raise EvaluationError(
            f"cannot compare {fact!r} with {operand!r}: both must be numbers or money amounts"
        )
    return {
        "above": got > want,
        "at_least": got >= want,
        "below": got < want,
        "at_most": got <= want,
    }[op]


def output_value(text: str) -> Any:
    """The value an action sets: yes/no become booleans, plain numbers stay numbers."""
    b = as_bool(text)
    if b is not None:
        return b
    if re.fullmatch(r"-?\d+", text.strip()):
        return int(text.strip())
    return text
