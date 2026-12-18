"""The intake settings and the document upload settings (``config`` schema), MK2-03-02.

Two kinds of setting, both kept as **versions** (a save adds the next version and moves
``is_current``; no row is edited, so an earlier version stays readable):

* **intake settings**, one set per customer type (``config.intake_settings``): the steps of the
  customer intake wizard. A step holds either questions (each names a ``config.data_field``) or
  documents (each names a ``config.document_type``).
* **document upload settings**, one set for the portal (``config.document_upload_settings``): the
  largest file and the allowed content types the customer API checks an upload against.

This module is the one place that reads and writes those tables, so the customer API (which reads
them) and the Workflow Runner's configurator routes (which write them) cannot disagree. The
functions take a session and never commit: the caller does, after it has checked what it must.

No personal data lives in these settings, so a saved version is also written, in full, to
``config.config_change_log`` (who, what, when).
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

# content type -> (the name shown to a person, the file extensions the browser accepts). These are
# the types the customer API can check by their first bytes, so a setting can only choose among
# them.
SUPPORTED_UPLOAD_TYPES: dict[str, tuple[str, tuple[str, ...]]] = {
    "application/pdf": ("PDF", (".pdf",)),
    "application/msword": ("DOC", (".doc",)),
    _DOCX: ("DOCX", (".docx",)),
    "image/png": ("PNG", (".png",)),
    "image/jpeg": ("JPEG", (".jpg", ".jpeg")),
}

# What the customer API had written in code before there were settings. Used when no database is
# configured (local, in-memory mode) or no version has been saved.
DEFAULT_MAX_FILE_BYTES = 10_000_000
# No setting may go above this: the API reads the body as a stream, but it is still a limit on what
# one request costs.
MAX_FILE_BYTES_CEILING = 50_000_000


@dataclass(frozen=True)
class UploadSettings:
    """The rules for an uploaded document. ``version_no`` 0 + ``is_default`` is the built-in set."""

    version_no: int
    max_file_bytes: int
    allowed_content_types: tuple[str, ...]
    is_default: bool = False

    @property
    def allowed_extensions(self) -> tuple[str, ...]:
        """The extensions of the allowed types, in the order of ``SUPPORTED_UPLOAD_TYPES``."""
        found: list[str] = []
        for content_type, (_, extensions) in SUPPORTED_UPLOAD_TYPES.items():
            if content_type in self.allowed_content_types:
                found.extend(extensions)
        return tuple(found)

    @property
    def type_labels(self) -> tuple[str, ...]:
        """The names of the allowed types ("PDF", "DOC", ...), for a message to a person."""
        return tuple(
            label
            for content_type, (label, _) in SUPPORTED_UPLOAD_TYPES.items()
            if content_type in self.allowed_content_types
        )


DEFAULT_UPLOAD_SETTINGS = UploadSettings(
    version_no=0,
    max_file_bytes=DEFAULT_MAX_FILE_BYTES,
    allowed_content_types=tuple(SUPPORTED_UPLOAD_TYPES),
    is_default=True,
)


@dataclass(frozen=True)
class IntakeSettings:
    """The saved intake steps of one customer type (the shape is checked when it is saved)."""

    customer_type: str
    version_no: int
    steps: list[dict[str, Any]]


def _as_json(value: Any) -> Any:
    """asyncpg hands a jsonb column back as text unless a codec is set."""
    return json.loads(value) if isinstance(value, str) else value


# ------------------------------------------------------------------------------------------- read
async def load_upload_settings(session: AsyncSession) -> UploadSettings | None:
    """The current document upload settings, or None if none was ever saved."""
    row = (
        await session.execute(
            text(
                "SELECT version_no, max_file_bytes, allowed_content_types "
                "FROM config.document_upload_settings WHERE is_current"
            )
        )
    ).first()
    if row is None:
        return None
    return UploadSettings(
        version_no=row[0], max_file_bytes=row[1], allowed_content_types=tuple(row[2])
    )


async def load_intake_settings(session: AsyncSession, customer_type: str) -> IntakeSettings | None:
    """The current intake settings of a customer type, or None if none was ever saved."""
    row = (
        await session.execute(
            text(
                "SELECT s.version_no, s.steps FROM config.intake_settings s "
                "JOIN config.customer_type t ON t.uid = s.customer_type_uid "
                "WHERE t.customer_type_key = :k AND s.is_current"
            ),
            {"k": customer_type},
        )
    ).first()
    if row is None:
        return None
    return IntakeSettings(customer_type=customer_type, version_no=row[0], steps=_as_json(row[1]))


async def customer_type_uid(session: AsyncSession, customer_type: str) -> uuid.UUID | None:
    row = (
        await session.execute(
            text("SELECT uid FROM config.customer_type WHERE customer_type_key = :k"),
            {"k": customer_type},
        )
    ).first()
    return row[0] if row else None


async def unknown_data_fields(session: AsyncSession, keys: Iterable[str]) -> list[str]:
    """The keys among ``keys`` that are not a ``config.data_field`` (sorted)."""
    wanted = sorted(set(keys))
    if not wanted:
        return []
    rows = await session.execute(
        text("SELECT field_key FROM config.data_field WHERE field_key = ANY(:k)"), {"k": wanted}
    )
    return sorted(set(wanted) - {r[0] for r in rows})


async def unknown_document_types(session: AsyncSession, keys: Iterable[str]) -> list[str]:
    """The keys among ``keys`` that are not a ``config.document_type`` (sorted)."""
    wanted = sorted(set(keys))
    if not wanted:
        return []
    rows = await session.execute(
        text("SELECT type_key FROM config.document_type WHERE type_key = ANY(:k)"), {"k": wanted}
    )
    return sorted(set(wanted) - {r[0] for r in rows})


# ------------------------------------------------------------------------------------------ write
async def _log_change(
    session: AsyncSession,
    actor: uuid.UUID,
    table: str,
    row_uid: uuid.UUID,
    action: str,
    old: Any,
    new: Any,
) -> None:
    await session.execute(
        text(
            "INSERT INTO config.config_change_log (created_by, table_name, row_uid, action, "
            "old_values, new_values, txn_id) VALUES (:a, :t, :r, :x, CAST(:o AS jsonb), "
            "CAST(:n AS jsonb), txid_current())"
        ),
        {
            "a": actor,
            "t": table,
            "r": row_uid,
            "x": action,
            "o": json.dumps(old, default=str),
            "n": json.dumps(new, default=str),
        },
    )


async def save_upload_settings(
    session: AsyncSession,
    actor: uuid.UUID,
    *,
    max_file_bytes: int,
    allowed_content_types: list[str],
) -> int:
    """Save the next version of the upload settings and make it current. Returns its number.

    Two saves at the same moment cannot both win: the second one hits the one-current index or the
    unique version number and raises ``IntegrityError`` (the caller answers 409).
    """
    old = (
        await session.execute(
            text(
                "SELECT version_no, max_file_bytes, allowed_content_types "
                "FROM config.document_upload_settings WHERE is_current"
            )
        )
    ).first()
    latest = (
        await session.execute(
            text("SELECT coalesce(max(version_no), 0) FROM config.document_upload_settings")
        )
    ).scalar_one()
    version = latest + 1
    if old is not None:
        await session.execute(
            text(
                "UPDATE config.document_upload_settings SET is_current = false, "
                "updated_by = :a WHERE is_current"
            ),
            {"a": actor},
        )
    new_uid = (
        await session.execute(
            text(
                "INSERT INTO config.document_upload_settings (created_by, updated_by, version_no, "
                "max_file_bytes, allowed_content_types) VALUES (:a, :a, :v, :m, "
                "CAST(:t AS text[])) RETURNING uid"
            ),
            {"a": actor, "v": version, "m": max_file_bytes, "t": allowed_content_types},
        )
    ).scalar_one()
    await _log_change(
        session,
        actor,
        "document_upload_settings",
        new_uid,
        "update" if old is not None else "insert",
        None
        if old is None
        else {
            "version_no": old[0],
            "max_file_bytes": old[1],
            "allowed_content_types": list(old[2]),
        },
        {
            "version_no": version,
            "max_file_bytes": max_file_bytes,
            "allowed_content_types": allowed_content_types,
        },
    )
    return int(version)


async def save_intake_settings(
    session: AsyncSession,
    actor: uuid.UUID,
    *,
    customer_type_uid: uuid.UUID,
    steps: list[dict[str, Any]],
) -> int:
    """Save the next version of a customer type's intake settings and make it current.

    Returns the version number (1 for the first save). The steps are checked by the caller.
    Concurrent saves are handled as in ``save_upload_settings``.
    """
    old = (
        await session.execute(
            text(
                "SELECT version_no, steps FROM config.intake_settings "
                "WHERE customer_type_uid = :c AND is_current"
            ),
            {"c": customer_type_uid},
        )
    ).first()
    latest = (
        await session.execute(
            text(
                "SELECT coalesce(max(version_no), 0) FROM config.intake_settings "
                "WHERE customer_type_uid = :c"
            ),
            {"c": customer_type_uid},
        )
    ).scalar_one()
    version = latest + 1
    if old is not None:
        await session.execute(
            text(
                "UPDATE config.intake_settings SET is_current = false, updated_by = :a "
                "WHERE customer_type_uid = :c AND is_current"
            ),
            {"a": actor, "c": customer_type_uid},
        )
    new_uid = (
        await session.execute(
            text(
                "INSERT INTO config.intake_settings (created_by, updated_by, customer_type_uid, "
                "version_no, steps) VALUES (:a, :a, :c, :v, CAST(:s AS jsonb)) RETURNING uid"
            ),
            {"a": actor, "c": customer_type_uid, "v": version, "s": json.dumps(steps)},
        )
    ).scalar_one()
    await _log_change(
        session,
        actor,
        "intake_settings",
        new_uid,
        "update" if old is not None else "insert",
        None if old is None else {"version_no": old[0], "steps": _as_json(old[1])},
        {"version_no": version, "steps": steps},
    )
    return int(version)
