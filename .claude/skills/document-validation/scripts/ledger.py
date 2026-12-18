"""Memory of earlier validations: lookup, record and list.

The ledger is a JSON Lines file, one line per validation, append-only (the newest line for a
fingerprint wins). It holds hashes, the document type, dates and the verdict. It never holds a
name, an address, document contents or a document number in clear: the number is only ever
turned into `identity_key`, an HMAC keyed with a per-machine salt kept beside the ledger.

Usage:
    python ledger.py lookup --fingerprint sha256:<hex> [--type T --document-number N]
    python ledger.py record --fingerprint sha256:<hex> --verdict valid|invalid|needs_review
                            [--type T] [--document-number N] [--document-date D]
                            [--period-start D] [--period-end D] [--fiscal-year-end D]
                            [--issue-date D] [--expiry-date D]
    python ledger.py list
    python ledger.py catalog-version

Common options: --ledger-dir DIR (default: <repo>/.claude/document-validation, or the
DOCVAL_LEDGER_DIR environment variable), --catalog-version V (default: read from
references/document-types.md). Dates are YYYY-MM-DD. Output is one JSON object.
Standard library only.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

SKILL_DIR = Path(__file__).resolve().parent.parent
CATALOG_FILE = SKILL_DIR / "references" / "document-types.md"
LEDGER_NAME = "ledger.jsonl"
SALT_NAME = "salt"

VERDICTS = ("valid", "invalid", "needs_review")
TIME_FACT_FIELDS = (
    "document_date",
    "period_start",
    "period_end",
    "fiscal_year_end",
    "issue_date",
    "expiry_date",
)
ENTRY_FIELDS = (
    "fingerprint",
    "identity_key",
    "detected_type",
    "time_facts",
    "last_verdict",
    "validated_at",
    "catalog_version",
)

_FINGERPRINT_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
_TYPE_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
_CATALOG_VERSION_RE = re.compile(r"^\s*\**Catalog version:\**\s*`?([A-Za-z0-9._-]+)`?", re.M)


class LedgerError(ValueError):
    """A request the ledger refuses (bad input, unreadable catalog)."""


def default_ledger_dir() -> Path:
    override = os.environ.get("DOCVAL_LEDGER_DIR")
    if override:
        return Path(override)
    # scripts -> document-validation -> skills -> .claude
    return SKILL_DIR.parent.parent / "document-validation"


def read_catalog_version(catalog_file: Path = CATALOG_FILE) -> str:
    try:
        text = catalog_file.read_text(encoding="utf-8")
    except OSError as exc:
        raise LedgerError(f"cannot read the catalog: {catalog_file.name}") from exc
    match = _CATALOG_VERSION_RE.search(text)
    if not match:
        raise LedgerError("the catalog has no 'Catalog version:' line")
    return match.group(1)


def _check_fingerprint(value: str) -> str:
    if not _FINGERPRINT_RE.match(value):
        raise LedgerError("fingerprint must be 'sha256:' followed by 64 hex digits")
    return value


def _check_type(value: str | None) -> str | None:
    if value is None:
        return None
    if not _TYPE_RE.match(value):
        raise LedgerError("type must be a catalog slug such as 'bank_letter'")
    return value


def _check_date(name: str, value: str | None) -> str | None:
    if value is None:
        return None
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as exc:
        raise LedgerError(f"{name} must be a date as YYYY-MM-DD") from exc


def _load_salt(ledger_dir: Path) -> bytes:
    path = ledger_dir / SALT_NAME
    ledger_dir.mkdir(parents=True, exist_ok=True)
    try:
        # O_EXCL: of two processes starting together, only one creates the salt.
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return _read_salt(path)
    salt = secrets.token_bytes(32)
    with os.fdopen(fd, "w", encoding="ascii") as handle:
        handle.write(salt.hex())
    return salt


def _read_salt(path: Path) -> bytes:
    try:
        salt = bytes.fromhex(path.read_text(encoding="ascii").strip())
    except (OSError, ValueError) as exc:
        raise LedgerError(
            f"the salt file {path.name} is damaged; delete it to start a new one"
        ) from exc
    if len(salt) != 32:
        raise LedgerError(f"the salt file {path.name} is damaged; delete it to start a new one")
    return salt


def identity_key(ledger_dir: Path, doc_type: str, document_number: str) -> str:
    """Keyed hash of type + document number. The number itself is never stored."""
    normalised = re.sub(r"[^0-9A-Za-z]", "", document_number).upper()
    if not normalised:
        raise LedgerError("document number has no letters or digits")
    message = f"{doc_type}:{normalised}".encode()
    return "hmac-sha256:" + hmac.new(_load_salt(ledger_dir), message, hashlib.sha256).hexdigest()


def read_entries(ledger_dir: Path) -> tuple[list[dict[str, Any]], list[int]]:
    """All readable entries in file order, and the numbers of the damaged lines (skipped)."""
    path = ledger_dir / LEDGER_NAME
    entries: list[dict[str, Any]] = []
    damaged: list[int] = []
    if not path.exists():
        return entries, damaged
    # errors="replace": a truncated write must give a damaged line, not a traceback.
    with open(path, encoding="utf-8", errors="replace") as handle:
        for number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                damaged.append(number)
                continue
            if (
                not isinstance(entry, dict)
                or not isinstance(entry.get("fingerprint"), str)
                or entry.get("last_verdict") not in VERDICTS
            ):
                damaged.append(number)
                continue
            entries.append(entry)
    return entries, damaged


def lookup(
    ledger_dir: Path,
    fingerprint: str,
    catalog_version: str,
    doc_type: str | None = None,
    document_number: str | None = None,
) -> dict[str, Any]:
    """Find the newest entry for this file, or for the same document under another fingerprint.

    `reuse_type` is true only when the stored type can stand in for identification: the same
    file, the same catalog version, and an earlier verdict that was a decision (not needs_review).
    """
    _check_fingerprint(fingerprint)
    _check_type(doc_type)
    entries, damaged = read_entries(ledger_dir)
    entry: dict[str, Any] | None = None
    match: str | None = None
    for candidate in reversed(entries):
        if candidate["fingerprint"] == fingerprint:
            entry, match = candidate, "fingerprint"
            break
    if entry is None and doc_type and document_number:
        key = identity_key(ledger_dir, doc_type, document_number)
        for candidate in reversed(entries):
            if candidate.get("identity_key") == key:
                entry, match = candidate, "identity_key"
                break
    catalog_current = entry is not None and entry.get("catalog_version") == catalog_version
    reuse_type = bool(
        entry is not None
        and match == "fingerprint"
        and catalog_current
        and entry.get("detected_type")
        and entry["last_verdict"] != "needs_review"
    )
    return {
        "hit": entry is not None,
        "match": match,
        "catalog_current": catalog_current,
        "reuse_type": reuse_type,
        "entry": entry,
        "damaged_lines": damaged,
    }


def record(
    ledger_dir: Path,
    fingerprint: str,
    verdict: str,
    catalog_version: str,
    doc_type: str | None = None,
    document_number: str | None = None,
    time_facts: dict[str, str | None] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    _check_fingerprint(fingerprint)
    _check_type(doc_type)
    if verdict not in VERDICTS:
        raise LedgerError("verdict must be valid, invalid or needs_review")
    # `valid` always has a type. `invalid` may have none: a look-alike of what was stated
    # (detected_type null, reason type_mismatch) is recorded without one.
    if verdict == "valid" and not doc_type:
        raise LedgerError("a valid verdict needs --type")
    facts = {name: _check_date(name, (time_facts or {}).get(name)) for name in TIME_FACT_FIELDS}
    key = (
        identity_key(ledger_dir, doc_type, document_number)
        if doc_type and document_number
        else None
    )
    entry = {
        "fingerprint": fingerprint,
        "identity_key": key,
        "detected_type": doc_type,
        "time_facts": {name: value for name, value in facts.items() if value},
        "last_verdict": verdict,
        "validated_at": (now or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "catalog_version": catalog_version,
    }
    ledger_dir.mkdir(parents=True, exist_ok=True)
    with open(ledger_dir / LEDGER_NAME, "a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, sort_keys=True) + "\n")
    return entry


def list_entries(ledger_dir: Path) -> dict[str, Any]:
    """The newest entry per fingerprint, newest first."""
    entries, damaged = read_entries(ledger_dir)
    latest: dict[str, dict[str, Any]] = {}
    for entry in entries:
        latest.pop(entry["fingerprint"], None)
        latest[entry["fingerprint"]] = entry
    return {"entries": list(reversed(latest.values())), "damaged_lines": damaged}


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Document validation ledger")
    parser.add_argument("--ledger-dir", type=Path, default=None)
    parser.add_argument("--catalog-version", default=None)
    sub = parser.add_subparsers(dest="command", required=True)

    look = sub.add_parser("lookup")
    look.add_argument("--fingerprint", required=True)
    look.add_argument("--type", dest="doc_type")
    look.add_argument("--document-number")

    rec = sub.add_parser("record")
    rec.add_argument("--fingerprint", required=True)
    rec.add_argument("--verdict", required=True)
    rec.add_argument("--type", dest="doc_type")
    rec.add_argument("--document-number")
    for name in TIME_FACT_FIELDS:
        rec.add_argument("--" + name.replace("_", "-"), dest=name)

    sub.add_parser("list")
    sub.add_parser("catalog-version")
    return parser


def main(argv: list[str]) -> int:
    args = _parser().parse_args(argv)
    ledger_dir = args.ledger_dir or default_ledger_dir()
    try:
        if args.command == "list":
            out = list_entries(ledger_dir)
        else:
            version = args.catalog_version or read_catalog_version()
            if args.command == "catalog-version":
                out = {"catalog_version": version}
            elif args.command == "lookup":
                out = lookup(
                    ledger_dir, args.fingerprint, version, args.doc_type, args.document_number
                )
            else:
                out = {
                    "recorded": record(
                        ledger_dir,
                        args.fingerprint,
                        args.verdict,
                        version,
                        args.doc_type,
                        args.document_number,
                        {name: getattr(args, name) for name in TIME_FACT_FIELDS},
                    )
                }
    except LedgerError as exc:
        print(json.dumps({"error": str(exc)}))
        return 2
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
