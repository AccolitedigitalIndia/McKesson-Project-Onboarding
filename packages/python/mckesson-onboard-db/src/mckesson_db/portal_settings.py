"""The document upload rules and the intake wizard (``config`` schema), MK2-03-02.

Two kinds of setting, in the tables the OnBoard data model defines for them:

* **document type versions** (``config.document_type_version``): the rules of one document type,
  the largest file and the accepted content types (a regular expression). The limit depends on the
  document type, not on the portal. A save adds a ``draft``; an administrator **publishes** it,
  which retires the version published before. A document type with no published version has no
  rules, and an upload of it is refused.
* **the intake wizard** (``config.wizard_step`` and ``config.wizard_step_field``): the pages the
  customer sees for a customer type. A page asks data fields (questions) or shows the documents the
  customer type requires (those stay in ``config.document_requirement``). Saving a wizard
  publishes a new set of pages and retires the previous set.

This module is the one place that reads and writes those tables, so the customer API (which reads
them) and the Workflow Runner's configurator routes (which write them) cannot disagree. The
functions take a session and never commit: the caller does, after it has checked what it must.

No personal data lives in these settings, so a change is also written, in full, to
``config.config_change_log`` (who, what, when).
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

_DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

# content type -> (the name shown to a person, the file extensions the browser accepts). These are
# the types the customer API can check by their first bytes, so a rule can only choose among them.
SUPPORTED_UPLOAD_TYPES: dict[str, tuple[str, tuple[str, ...]]] = {
    "application/pdf": ("PDF", (".pdf",)),
    "application/msword": ("DOC", (".doc",)),
    _DOCX: ("DOCX", (".docx",)),
    "image/png": ("PNG", (".png",)),
    "image/jpeg": ("JPEG", (".jpg", ".jpeg")),
}

# What the customer API had written in code before there were settings.
DEFAULT_MAX_FILE_BYTES = 10_000_000
# No rule may go above this: the API reads the body as a stream, but it is still a limit on what
# one request costs.
MAX_FILE_BYTES_CEILING = 50_000_000
# The scope of the customer intake wizard (the Provider Solutions workflow).
WIZARD_SCOPE = "provider"


class RuleError(Exception):
    """A document rule cannot be saved or published as asked. ``code`` names why."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def rule_regex(content_types: Iterable[str]) -> str:
    """The regular expression that accepts exactly these content types."""
    return "^(" + "|".join(re.escape(t) for t in content_types) + ")$"


@dataclass(frozen=True)
class DocumentRule:
    """The upload rule of one document type (one version of it)."""

    type_key: str
    name: str
    version_no: int
    max_file_bytes: int
    content_type_rule: str
    status: str = "published"

    def allows(self, content_type: str) -> bool:
        try:
            return re.fullmatch(self.content_type_rule, content_type) is not None
        except re.error:
            return False

    @property
    def allowed_content_types(self) -> tuple[str, ...]:
        """The supported types this rule accepts, in the order of ``SUPPORTED_UPLOAD_TYPES``."""
        return tuple(t for t in SUPPORTED_UPLOAD_TYPES if self.allows(t))

    @property
    def allowed_extensions(self) -> tuple[str, ...]:
        found: list[str] = []
        for content_type in self.allowed_content_types:
            found.extend(SUPPORTED_UPLOAD_TYPES[content_type][1])
        return tuple(found)

    @property
    def type_labels(self) -> tuple[str, ...]:
        """The names of the allowed types ("PDF", "DOC", ...), for a message to a person."""
        return tuple(SUPPORTED_UPLOAD_TYPES[t][0] for t in self.allowed_content_types)


@dataclass(frozen=True)
class WizardSettings:
    """The published pages of a customer type's intake wizard."""

    customer_type: str
    version_no: int
    steps: list[dict[str, Any]]


# --------------------------------------------------------------------------------- document rules
_RULE_COLUMNS = (
    "t.type_key, t.name, v.version_no, v.max_file_size_bytes, v.content_type_rule, v.status"
)


def _rule(row: Any) -> DocumentRule:
    return DocumentRule(
        type_key=row[0],
        name=row[1],
        version_no=row[2],
        max_file_bytes=row[3],
        content_type_rule=row[4],
        status=row[5],
    )


async def document_type_exists(session: AsyncSession, type_key: str) -> bool:
    row = await session.execute(
        text("SELECT 1 FROM config.document_type WHERE type_key = :k"), {"k": type_key}
    )
    return row.first() is not None


async def document_type_uid(session: AsyncSession, type_key: str) -> uuid.UUID | None:
    row = (
        await session.execute(
            text("SELECT uid FROM config.document_type WHERE type_key = :k"), {"k": type_key}
        )
    ).first()
    return row[0] if row else None


async def load_document_rule(session: AsyncSession, type_key: str) -> DocumentRule | None:
    """The published rule of a document type that applies today, or None if there is none."""
    row = (
        await session.execute(
            text(
                f"SELECT {_RULE_COLUMNS} FROM config.document_type_version v "
                "JOIN config.document_type t ON t.uid = v.document_type_uid "
                "WHERE t.type_key = :k AND v.status = 'published' AND v.valid_from <= CURRENT_DATE "
                "AND (v.valid_to IS NULL OR v.valid_to >= CURRENT_DATE)"
            ),
            {"k": type_key},
        )
    ).first()
    return _rule(row) if row else None


async def load_document_rules(session: AsyncSession) -> list[DocumentRule]:
    """The published rule of every document type that has one, by type key."""
    rows = await session.execute(
        text(
            f"SELECT {_RULE_COLUMNS} FROM config.document_type_version v "
            "JOIN config.document_type t ON t.uid = v.document_type_uid "
            "WHERE v.status = 'published' AND v.valid_from <= CURRENT_DATE "
            "AND (v.valid_to IS NULL OR v.valid_to >= CURRENT_DATE) ORDER BY t.type_key"
        )
    )
    return [_rule(r) for r in rows]


async def load_rule_versions(session: AsyncSession, type_key: str) -> list[DocumentRule]:
    """Every version of a document type's rule (drafts and retired ones too), newest first."""
    rows = await session.execute(
        text(
            f"SELECT {_RULE_COLUMNS} FROM config.document_type_version v "
            "JOIN config.document_type t ON t.uid = v.document_type_uid "
            "WHERE t.type_key = :k ORDER BY v.version_no DESC"
        ),
        {"k": type_key},
    )
    return [_rule(r) for r in rows]


async def version_uid(session: AsyncSession, type_key: str, version_no: int) -> uuid.UUID | None:
    row = (
        await session.execute(
            text(
                "SELECT v.uid FROM config.document_type_version v "
                "JOIN config.document_type t ON t.uid = v.document_type_uid "
                "WHERE t.type_key = :k AND v.version_no = :n"
            ),
            {"k": type_key, "n": version_no},
        )
    ).first()
    return row[0] if row else None


async def published_version_uid(session: AsyncSession, type_key: str) -> uuid.UUID | None:
    """The uid of the version ``load_document_rule`` returns (recorded on an upload)."""
    row = (
        await session.execute(
            text(
                "SELECT v.uid FROM config.document_type_version v "
                "JOIN config.document_type t ON t.uid = v.document_type_uid "
                "WHERE t.type_key = :k AND v.status = 'published' "
                "AND v.valid_from <= CURRENT_DATE "
                "AND (v.valid_to IS NULL OR v.valid_to >= CURRENT_DATE)"
            ),
            {"k": type_key},
        )
    ).first()
    return row[0] if row else None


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


async def save_rule_draft(
    session: AsyncSession,
    actor: uuid.UUID,
    type_key: str,
    *,
    max_file_bytes: int,
    allowed_content_types: list[str],
) -> int:
    """Save a draft of a document type's rule and return its version number.

    A type has one open draft: saving again changes that draft, it does not add another. A new
    draft takes the next version number. Nothing is published until ``publish_rule``.
    Two saves at the same moment cannot both win: the second hits the one-draft index or the
    unique version number and raises ``IntegrityError`` (the caller answers 409).
    """
    type_row = (
        await session.execute(
            text("SELECT uid FROM config.document_type WHERE type_key = :k"), {"k": type_key}
        )
    ).first()
    if type_row is None:
        raise RuleError("unknown_document_type", f"No document type has the key {type_key}")
    type_uid = type_row[0]
    rule = rule_regex(allowed_content_types)
    new = {
        "type_key": type_key,
        "max_file_size_bytes": max_file_bytes,
        "content_type_rule": rule,
    }
    draft = (
        await session.execute(
            text(
                "SELECT uid, version_no, max_file_size_bytes, content_type_rule "
                "FROM config.document_type_version "
                "WHERE document_type_uid = :t AND status = 'draft'"
            ),
            {"t": type_uid},
        )
    ).first()
    if draft is not None:
        await session.execute(
            text(
                "UPDATE config.document_type_version SET max_file_size_bytes = :m, "
                "content_type_rule = :r, updated_by = :a WHERE uid = :u"
            ),
            {"m": max_file_bytes, "r": rule, "a": actor, "u": draft[0]},
        )
        await _log_change(
            session,
            actor,
            "document_type_version",
            draft[0],
            "update",
            {"max_file_size_bytes": draft[2], "content_type_rule": draft[3]},
            {**new, "version_no": draft[1], "status": "draft"},
        )
        return int(draft[1])
    version = (
        await session.execute(
            text(
                "SELECT coalesce(max(version_no), 0) + 1 FROM config.document_type_version "
                "WHERE document_type_uid = :t"
            ),
            {"t": type_uid},
        )
    ).scalar_one()
    new_uid = (
        await session.execute(
            text(
                "INSERT INTO config.document_type_version (created_by, updated_by, "
                "document_type_uid, version_no, content_type_rule, max_file_size_bytes) "
                "VALUES (:a, :a, :t, :v, :r, :m) RETURNING uid"
            ),
            {"a": actor, "t": type_uid, "v": version, "r": rule, "m": max_file_bytes},
        )
    ).scalar_one()
    await _log_change(
        session,
        actor,
        "document_type_version",
        new_uid,
        "insert",
        None,
        {**new, "version_no": version, "status": "draft"},
    )
    return int(version)


async def publish_rule(
    session: AsyncSession,
    actor: uuid.UUID,
    type_key: str,
    version_no: int,
    *,
    check_approver: bool,
) -> None:
    """Publish a draft: it becomes the rule of the document type and the previous one is retired.

    ``check_approver``: the data model asks that the person who approves is not the person who
    created the row, and CLAUDE.md that the approver is never an editor of the draft: so the
    publisher is neither its creator nor its last editor. It is True for a signed-in person. The
    local Workflow Runner has no sign-in and acts as the system user, so the caller passes False
    there.
    """
    row = (
        await session.execute(
            text(
                "SELECT v.uid, v.status, v.created_by, v.max_file_size_bytes, v.content_type_rule, "
                "v.document_type_uid, v.updated_by FROM config.document_type_version v "
                "JOIN config.document_type t ON t.uid = v.document_type_uid "
                "WHERE t.type_key = :k AND v.version_no = :n"
            ),
            {"k": type_key, "n": version_no},
        )
    ).first()
    if row is None:
        raise RuleError("rule_not_found", "No such version of this document type's rule")
    if row[1] != "draft":
        raise RuleError("rule_not_draft", f"Only a draft can be published (this one is {row[1]})")
    # Four-eyes: neither the person who started the draft (created_by) nor the last person who
    # changed it (updated_by: a re-save edits the draft in place) may publish it.
    if check_approver and actor in (row[2], row[6]):
        raise RuleError(
            "same_approver",
            "A different person than the one who saved or last changed the draft must publish it",
        )
    previous = (
        await session.execute(
            text(
                "SELECT uid, version_no FROM config.document_type_version "
                "WHERE document_type_uid = :t AND status = 'published'"
            ),
            {"t": row[5]},
        )
    ).first()
    if previous is not None:
        await session.execute(
            text(
                "UPDATE config.document_type_version SET status = 'retired', "
                "valid_to = CURRENT_DATE, updated_by = :a WHERE uid = :u"
            ),
            {"a": actor, "u": previous[0]},
        )
        await _log_change(
            session,
            actor,
            "document_type_version",
            previous[0],
            "update",
            {"status": "published", "version_no": previous[1]},
            {"status": "retired", "version_no": previous[1]},
        )
    await session.execute(
        text(
            "UPDATE config.document_type_version SET status = 'published', approved_by = :a, "
            "approved_at = now(), valid_from = CURRENT_DATE, valid_to = NULL, updated_by = :a "
            "WHERE uid = :u"
        ),
        {"a": actor, "u": row[0]},
    )
    await _log_change(
        session,
        actor,
        "document_type_version",
        row[0],
        "update",
        {"status": "draft", "version_no": version_no},
        {
            "status": "published",
            "version_no": version_no,
            "type_key": type_key,
            "max_file_size_bytes": row[3],
            "content_type_rule": row[4],
        },
    )


# -------------------------------------------------------------------------------- intake wizard
async def load_wizard(session: AsyncSession, customer_type: str) -> WizardSettings | None:
    """The published intake pages of a customer type, or None if none were ever saved.

    A questions page lists its data fields in order. A documents page lists the documents the
    customer type requires (``config.document_requirement``): they are not stored in the wizard.
    """
    rows = (
        await session.execute(
            text(
                "SELECT s.uid, s.step_key, s.name, s.kind, s.version_no FROM config.wizard_step s "
                "JOIN config.customer_type c ON c.uid = s.customer_type_uid "
                "WHERE c.customer_type_key = :k AND s.config_scope = :sc "
                "AND s.status = 'published' AND s.is_enabled ORDER BY s.position"
            ),
            {"k": customer_type, "sc": WIZARD_SCOPE},
        )
    ).all()
    if not rows:
        return None
    steps: list[dict[str, Any]] = []
    for uid, key, name, kind, _ in rows:
        step: dict[str, Any] = {
            "key": key,
            "title": name,
            "kind": kind,
            "questions": [],
            "documents": [],
        }
        if kind == "questions":
            fields = await session.execute(
                text(
                    "SELECT f.field_key, f.label, sf.is_required FROM config.wizard_step_field sf "
                    "JOIN config.data_field f ON f.uid = sf.data_field_uid "
                    "WHERE sf.wizard_step_uid = :s ORDER BY sf.position"
                ),
                {"s": uid},
            )
            step["questions"] = [
                {"field_key": r[0], "label": r[1], "required": r[2]} for r in fields
            ]
        else:
            docs = await session.execute(
                text(
                    "SELECT t.type_key, t.name, r.required FROM config.document_requirement r "
                    "JOIN config.document_type t ON t.uid = r.document_type_uid "
                    "JOIN config.customer_type c ON c.uid = r.customer_type_uid "
                    "WHERE c.customer_type_key = :k ORDER BY t.type_key"
                ),
                {"k": customer_type},
            )
            step["documents"] = [
                {"document_type": r[0], "label": r[1], "required": r[2]} for r in docs
            ]
        steps.append(step)
    return WizardSettings(customer_type=customer_type, version_no=rows[0][4], steps=steps)


async def save_wizard(
    session: AsyncSession,
    actor: uuid.UUID,
    *,
    customer_type_uid: uuid.UUID,
    steps: list[dict[str, Any]],
) -> int:
    """Publish a new set of intake pages for a customer type and retire the previous set.

    ``steps`` are ``{"key", "title", "kind", "questions": [{"field_key", "required"}]}`` in the
    order they are shown. A documents page holds no document: they come from
    ``config.document_requirement``. The caller checks that every data field exists. Returns the
    version number of the new set (1 for the first).

    Unlike a document rule, the intake pages have NO draft and no second approver: a save publishes
    at once (``approved_by`` is the person saving). That is intended for this story (the intake
    wizard is configuration of what is asked, not a limit that decides whether a document is
    accepted); add a draft step here if the product asks for the same four-eyes.

    Two saves for the same customer type are serialized by a lock held until the transaction ends,
    so the second reads the version the first wrote and takes the next one: two sets can never
    share a version number (the table has no unique key on it).
    """
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
        {"k": f"wizard:{WIZARD_SCOPE}:{customer_type_uid}"},
    )
    latest = (
        await session.execute(
            text(
                "SELECT coalesce(max(version_no), 0) FROM config.wizard_step "
                "WHERE config_scope = :sc AND customer_type_uid = :c"
            ),
            {"sc": WIZARD_SCOPE, "c": customer_type_uid},
        )
    ).scalar_one()
    version = latest + 1
    retired = await session.execute(
        text(
            "UPDATE config.wizard_step SET status = 'retired', updated_by = :a "
            "WHERE config_scope = :sc AND customer_type_uid = :c AND status = 'published' "
            "RETURNING uid"
        ),
        {"a": actor, "sc": WIZARD_SCOPE, "c": customer_type_uid},
    )
    old_uids = [str(r[0]) for r in retired]
    new_uids: list[str] = []
    for position, step in enumerate(steps, start=1):
        step_uid = (
            await session.execute(
                text(
                    "INSERT INTO config.wizard_step (created_by, updated_by, config_scope, "
                    "customer_type_uid, step_key, name, position, kind, version_no, status, "
                    "approved_by, approved_at) VALUES (:a, :a, :sc, :c, :k, :n, :p, :kind, :v, "
                    "'published', :a, now()) RETURNING uid"
                ),
                {
                    "a": actor,
                    "sc": WIZARD_SCOPE,
                    "c": customer_type_uid,
                    "k": step["key"],
                    "n": step["title"],
                    "p": position,
                    "kind": step["kind"],
                    "v": version,
                },
            )
        ).scalar_one()
        new_uids.append(str(step_uid))
        for field_position, question in enumerate(step.get("questions", []), start=1):
            await session.execute(
                text(
                    "INSERT INTO config.wizard_step_field (created_by, updated_by, "
                    "wizard_step_uid, data_field_uid, position, is_required) "
                    "SELECT :a, :a, :s, f.uid, :p, :r FROM config.data_field f "
                    "WHERE f.field_key = :k"
                ),
                {
                    "a": actor,
                    "s": step_uid,
                    "p": field_position,
                    "r": bool(question.get("required", False)),
                    "k": question["field_key"],
                },
            )
    await _log_change(
        session,
        actor,
        "wizard_step",
        uuid.UUID(new_uids[0]),
        "update" if old_uids else "insert",
        {"retired_step_uids": old_uids} if old_uids else None,
        {"version_no": version, "step_keys": [s["key"] for s in steps], "step_uids": new_uids},
    )
    return int(version)
