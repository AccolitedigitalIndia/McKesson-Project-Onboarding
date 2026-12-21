"""Turn an entity (a model, a row, a dict) into a plain JSON snapshot, and compare two snapshots."""

from __future__ import annotations

import dataclasses
import enum
import re
import uuid
from collections.abc import Iterable, Mapping
from datetime import date, datetime
from decimal import Decimal
from typing import Any

REDACTED = "[redacted]"

# A key whose value is never stored, whatever the route says: a credential has no place in a record
# that Compliance reads and nobody can edit. A key is split into words at ``_``, ``-`` and a change
# of case (``apiKey``, ``api_key`` and ``api-key`` are the words api + key), and matches when one
# word is in ``SENSITIVE_WORDS`` or the joined words are in ``SENSITIVE_JOINED``. So ``otp_code``
# and ``password_hash`` match, ``footprint`` and ``tokens_used`` do not. A route adds its own
# (names, emails) with ``redact_fields``.
SENSITIVE_WORDS = frozenset(
    {
        "password",
        "passwords",
        "passwd",
        "pwd",
        "secret",
        "secrets",
        "token",
        "hash",
        "answer",
        "answers",
        "otp",
        "authorization",
        "credential",
        "credentials",
        "ssn",
        "passcode",
        "bearer",
        "cookie",
        "jwt",
        "pin",
        "dob",
        "birth",
        "cvv",
    }
)
SENSITIVE_JOINED = ("apikey", "privatekey", "accesskey")


def _json(value: Any) -> Any:
    if value is None or isinstance(value, bool | int | float | str):
        return value
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, enum.Enum):
        return _json(value.value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, Mapping):
        return {str(k): _json(v) for k, v in value.items()}
    if isinstance(value, set | frozenset):
        return sorted((_json(v) for v in value), key=str)
    if isinstance(value, list | tuple):
        return [_json(v) for v in value]
    return str(value)


def snapshot(entity: object) -> dict[str, Any] | None:
    """The entity as a JSON-safe dict, or ``None`` for ``None``.

    Understands a pydantic model (``model_dump``), a mapping, a dataclass and a SQLAlchemy object
    (the columns already loaded: it never triggers a query). Anything else is a ``TypeError``.
    """
    if entity is None:
        return None
    if hasattr(entity, "model_dump"):
        data = entity.model_dump(mode="json")
    elif isinstance(entity, Mapping):
        data = dict(entity)
    elif dataclasses.is_dataclass(entity) and not isinstance(entity, type):
        data = dataclasses.asdict(entity)
    elif hasattr(entity, "_sa_instance_state"):
        state = entity._sa_instance_state
        data = {c.key: state.dict[c.key] for c in state.mapper.column_attrs if c.key in state.dict}
    else:
        raise TypeError(f"cannot take an audit snapshot of {type(entity).__name__}")
    result = _json(data)
    if not isinstance(result, dict):
        raise TypeError(f"an audit snapshot is a mapping, not {type(result).__name__}")
    return result


def changed_fields(old: Mapping[str, Any] | None, new: Mapping[str, Any] | None) -> list[str]:
    """The names of the fields that differ. A create lists every field of the new value, a delete
    every field of the old one; two equal snapshots (or two ``None``) give an empty list."""
    if old is None and new is None:
        return []
    if old is None:
        return sorted(new or {})
    if new is None:
        return sorted(old)
    return sorted(k for k in old.keys() | new.keys() if old.get(k) != new.get(k))


def _normal(key: str) -> str:
    return re.sub(r"[^a-z0-9]", "", key.lower())


def _words(key: str) -> list[str]:
    """``apiKey`` -> [api, key]; ``otp_code`` -> [otp, code]."""
    return [w.lower() for w in re.findall(r"[A-Z]+(?![a-z])|[A-Z][a-z]*|[a-z]+|[0-9]+", key)]


def _is_redacted(key: str, extra: frozenset[str]) -> bool:
    norm = _normal(key)
    return (
        norm in extra
        or any(word in SENSITIVE_WORDS for word in _words(key))
        or any(joined in norm for joined in SENSITIVE_JOINED)
    )


def _redact_value(value: Any, extra: frozenset[str]) -> Any:
    if isinstance(value, dict):
        return {
            k: (REDACTED if v is not None and _is_redacted(k, extra) else _redact_value(v, extra))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [_redact_value(v, extra) for v in value]
    return value


def redact(values: dict[str, Any] | None, extra: Iterable[str] = ()) -> dict[str, Any] | None:
    """The snapshot with the value of every credential key and every key in ``extra`` replaced, at
    any depth (a nested dict, a list of dicts)."""
    if values is None:
        return None
    redacted: dict[str, Any] = _redact_value(values, frozenset(_normal(e) for e in extra))
    return redacted
