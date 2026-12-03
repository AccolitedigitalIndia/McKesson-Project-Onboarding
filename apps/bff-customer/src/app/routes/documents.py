"""Document upload simulation.

PoC behavior summary — the canonical reference is each operation's
`description=` block (rendered into /docs and openapi.json):

    Uploads progress through accepted → validating → ready as a pure
    function of elapsed time since upload. Filename triggers force the
    `issues_detected` terminal state for demo purposes.

In-memory store; uploads vanish on restart. H1: DocuSign + Azure Blob.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from app import debug_controls
from app.access import require_customer_access
from app.auth import CurrentUser
from app.data.fixtures import load_customers
from app.limiter import limiter
from app.logging import get_logger
from authz_core import requires
from fastapi import APIRouter, File, Form, HTTPException, Path, Request, Response, UploadFile
from shared_api.schemas import DocumentUploadResponse, DocumentUploadStatusEnum

log = get_logger(__name__)

router = APIRouter()

_DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

_ACCEPTED_MIME_TYPES = frozenset(
    {
        "application/pdf",
        "application/msword",
        _DOCX_MIME,
        "image/png",
        "image/jpeg",
    }
)

# Magic-byte signatures for the accepted MIME types. The sniff happens on
# the first ~64 bytes of the upload; if the detected MIME doesn't match the
# client-asserted Content-Type we reject (415). Defense in depth against a
# .exe or polyglot uploaded with a spoofed Content-Type.
#
# Note: OLE compound (\xd0\xcf\x11\xe0...) is shared by .doc / .xls / .ppt;
# ZIP container (PK\x03\x04) is shared by .docx / .xlsx / .zip / .jar — we
# can't distinguish those subformats from magic bytes alone, which is the
# tradeoff for not pulling in libmagic. Acceptable for the PoC; H1 should
# evaluate python-magic or a server-side parser if file *contents* are
# ever persisted (today they're discarded after the size check).
_MIME_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"%PDF-", "application/pdf"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "application/msword"),
    (b"PK\x03\x04", _DOCX_MIME),
)
_SNIFF_BYTES = 64

_MAX_BYTES = 10_000_000  # 10 MB
_READ_CHUNK = 64_000
_MAX_FILENAME_LEN = 255  # POSIX limit; caps log/echo bloat from crafted filenames.
_MAX_CUSTOMER_ID_LEN = 64

_ACCEPTED_PHASE_SECS = 1.5
_VALIDATING_PHASE_SECS = 4.0

# 1h TTL keeps the in-memory store from growing without bound. Stale records
# age out so a long-lived staging instance doesn't accumulate forever.
_STORE_TTL_SECS = 3600.0

# Filename substrings that force `issues_detected`. The trailing dot is part
# of the trigger — `_REJECT.pdf` matches, `_REJECT_v2.pdf` does not.
# Retained alongside B1.7's /debug/controls override layer: the filename
# trigger is the zero-config path for fixture-driven demos and tests; the
# override is the facilitator's mid-demo switch (and can suppress the
# filename trigger via `documentRejection: false`).
_ISSUE_TRIGGERS = ("_REJECT.", "_INVALID.")

_FORCED_OUTCOME_ISSUES = "issues_detected"

_FORCED_ISSUES_MESSAGES = (
    "Document scan unreadable on page 2",
    "Required field missing: signature",
)


@dataclass
class _UploadRecord:
    upload_id: str
    user_id: str
    customer_id: str | None
    filename: str
    content_type: str
    size_bytes: int
    created_at: datetime
    forced_outcome: str | None


# Module-level so tests can clear it via an autouse fixture (see
# test_routes_documents.py). FastAPI's app.state would also work but is
# overkill for an in-memory PoC store; the limiter follows the same
# module-level pattern.
_UPLOAD_STORE: dict[str, _UploadRecord] = {}


def _now_utc() -> datetime:
    return datetime.now(UTC)


def _evict_expired(now: datetime) -> None:
    cutoff = now.timestamp() - _STORE_TTL_SECS
    stale = [k for k, v in _UPLOAD_STORE.items() if v.created_at.timestamp() < cutoff]
    for k in stale:
        del _UPLOAD_STORE[k]


def _sniff_mime(head: bytes) -> str | None:
    for signature, mime in _MIME_SIGNATURES:
        if head.startswith(signature):
            return mime
    return None


def _customer_exists(customer_id: str) -> bool:
    return any(c.id == customer_id for c in load_customers())


def _detect_forced_outcome(filename: str) -> str | None:
    if any(trigger in filename for trigger in _ISSUE_TRIGGERS):
        return _FORCED_OUTCOME_ISSUES
    return None


def _compute_status(
    record: _UploadRecord, now: datetime
) -> tuple[DocumentUploadStatusEnum, list[str]]:
    elapsed = (now - record.created_at).total_seconds()
    if elapsed < _ACCEPTED_PHASE_SECS:
        return DocumentUploadStatusEnum.accepted, []
    if elapsed < _VALIDATING_PHASE_SECS:
        return DocumentUploadStatusEnum.validating, []
    # B1.7 facilitator override applied after the validating window so
    # the timeline still shows progression — same place the natural
    # filename trigger fires. Tri-state: True forces issues_detected,
    # False suppresses any natural trigger and forces ready, None falls
    # through to the existing filename-trigger logic.
    override = debug_controls.get_document_override()
    if override is True:
        return DocumentUploadStatusEnum.issues_detected, list(_FORCED_ISSUES_MESSAGES)
    if override is False:
        return DocumentUploadStatusEnum.ready, []
    if record.forced_outcome == _FORCED_OUTCOME_ISSUES:
        return DocumentUploadStatusEnum.issues_detected, list(_FORCED_ISSUES_MESSAGES)
    return DocumentUploadStatusEnum.ready, []


def _to_response(
    record: _UploadRecord, status: DocumentUploadStatusEnum, issues: list[str], now: datetime
) -> DocumentUploadResponse:
    return DocumentUploadResponse(
        upload_id=record.upload_id,
        customer_id=record.customer_id,
        filename=record.filename,
        content_type=record.content_type,
        size_bytes=record.size_bytes,
        status=status,
        issues=issues,
        created_at=record.created_at.isoformat(timespec="seconds"),
        updated_at=now.isoformat(timespec="seconds"),
    )


_UPLOAD_DEMO_DESCRIPTION = """
Accepts a multipart upload and returns a stub processing record. State
advances on subsequent `GET /documents/{upload_id}` calls.

Limits: 10 MB; PDF / DOC / DOCX / PNG / JPEG. 415 on unsupported MIME
types, 413 on size overflow.

> **PoC demo paths**
>
> Filename triggers (case-sensitive substring match):
> - `*_REJECT.*` → forces `issues_detected` after the validating phase
> - `*_INVALID.*` → forces `issues_detected` after the validating phase
>
> All other uploads progress to `ready`. Facilitators can override or
> suppress these triggers globally via `PUT /debug/controls`
> (`documentRejection: true | false | null`).
"""


_DOCUMENT_UPLOAD_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {
        "content": {
            "application/json": {
                "examples": {
                    "accepted_initial": {
                        "summary": "Upload accepted — initial state",
                        "value": {
                            "uploadId": "9f2a1b3c-7d4e-4f02-a8b1-1234567890ab",
                            "customerId": "cust-patel-ophthalmology",
                            "filename": "Patel_DEA_Certificate.pdf",
                            "contentType": "application/pdf",
                            "sizeBytes": 412_330,
                            "status": "accepted",
                            "issues": [],
                            "createdAt": "2026-05-05T12:00:00Z",
                            "updatedAt": "2026-05-05T12:00:00Z",
                        },
                    },
                }
            }
        }
    },
    413: {"description": "File exceeds 10 MB limit"},
    415: {"description": "Unsupported media type"},
    422: {
        "description": "Form validation failed (customer_id too long, or unknown customer_id)",
        "content": {
            "application/json": {
                "examples": {
                    "customer_id_too_long": {
                        "summary": "customer_id form field exceeds 64-char limit",
                        "value": {
                            "detail": [
                                {
                                    "type": "string_too_long",
                                    "loc": ["body", "customer_id"],
                                    "msg": "String should have at most 64 characters",
                                    "input": "C" * 65,
                                    "ctx": {"max_length": 64},
                                }
                            ]
                        },
                    },
                    "unknown_customer": {
                        "summary": "customer_id does not exist (raised by route handler)",
                        "value": {"detail": "Unknown customer_id"},
                    },
                }
            }
        },
    },
}


@router.post(
    "/documents/upload",
    response_model=DocumentUploadResponse,
    description=_UPLOAD_DEMO_DESCRIPTION,
    responses=_DOCUMENT_UPLOAD_RESPONSES,
)
@requires("wizard.access")
# 10/min cap below the global 100/min default. Each upload is a 10 MB
# body and an in-memory record write — costlier than the average GET.
@limiter.limit("10/minute")  # type: ignore[untyped-decorator]
async def upload_document(
    request: Request,
    response: Response,
    user: CurrentUser,
    file: UploadFile = File(...),
    customer_id: str | None = Form(default=None, max_length=_MAX_CUSTOMER_ID_LEN),
) -> DocumentUploadResponse:
    content_type = file.content_type or "application/octet-stream"
    if content_type not in _ACCEPTED_MIME_TYPES:
        raise HTTPException(
            status_code=415,
            detail="Unsupported media type. Allowed: PDF, DOC, DOCX, PNG, JPEG.",
        )

    # H1: this check fires before the file stream, so a garbage id gets a
    # fast 422 while a valid id with an oversized file gets a slow 413 — a
    # timing oracle for "is this customer_id real?" Negligible against
    # today's 5 fixture customers (their IDs are committed in customers.json
    # and reflected in tests / OpenAPI examples); revisit when customers
    # come from a real store. H1 multi-tenancy will replace this with a
    # per-tenant ACL anyway.
    if customer_id is not None:
        # Whose customer is this? Another customer's id (or one that does not exist) is a 404 that
        # does not say which, so the upload cannot be used to find out which customers exist or to
        # attach a document to somebody else's case. Unscoped fixture mode keeps its 422 below.
        # This runs only when `customer_id` is sent (it is optional): an upload without one names
        # no customer, is keyed to the caller's own user, and so has no customer to check.
        await require_customer_access(customer_id, user)
        if not _customer_exists(customer_id):
            raise HTTPException(status_code=422, detail="Unknown customer_id")

    # Stream-count bytes so we reject oversized uploads without retaining
    # them in memory. `file.size` would be cheaper but isn't populated by
    # all multipart parsers; reading is the portable check.
    total = 0
    sniff_buffer = b""
    while True:
        chunk = await file.read(_READ_CHUNK)
        if not chunk:
            break
        if len(sniff_buffer) < _SNIFF_BYTES:
            sniff_buffer += chunk[: _SNIFF_BYTES - len(sniff_buffer)]
        total += len(chunk)
        if total > _MAX_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"File exceeds {_MAX_BYTES // 1_000_000} MB limit",
            )

    detected_mime = _sniff_mime(sniff_buffer)
    if detected_mime != content_type:
        # Reject when the file's magic bytes don't match the asserted
        # Content-Type — a .exe claiming to be application/pdf, a polyglot,
        # or a 0-byte upload with no signature at all.
        raise HTTPException(
            status_code=415,
            detail="File contents do not match the declared media type.",
        )

    now = _now_utc()
    _evict_expired(now)

    filename = (file.filename or "unnamed")[:_MAX_FILENAME_LEN]
    upload_id = f"upl-{uuid.uuid4().hex[:24]}"
    record = _UploadRecord(
        upload_id=upload_id,
        user_id=user.user_id,
        customer_id=customer_id,
        filename=filename,
        # Persist the sniffed MIME, not the client-asserted one. Downstream
        # consumers (and any future H1 storage layer) trust this field.
        content_type=detected_mime,
        size_bytes=total,
        created_at=now,
        forced_outcome=_detect_forced_outcome(filename),
    )
    _UPLOAD_STORE[upload_id] = record

    log.info(
        "documents_upload_accepted",
        upload_id=upload_id,
        customer_id=customer_id,
        filename=filename,
        # `content_type` mirrors the record's stored value (sniffed MIME).
        # `client_content_type` keeps the asserted header for forensics if
        # we ever relax the strict-match rule.
        content_type=record.content_type,
        client_content_type=content_type,
        size_bytes=total,
        forced_outcome=record.forced_outcome,
        user_id=user.user_id,
    )

    # On the initial response `updated_at` deliberately mirrors `created_at` —
    # the record hasn't transitioned, so there's nothing newer to report.
    return _to_response(record, DocumentUploadStatusEnum.accepted, [], record.created_at)


_GET_DEMO_DESCRIPTION = """
Returns the current processing state for an upload. Status is a pure
function of elapsed time since upload:

- `< 1.5s` → `accepted`
- `1.5–4s` → `validating`
- `≥ 4s` → `ready`, or `issues_detected` if the upload's filename
  matched a demo trigger or the `documentRejection` override is set.

> **PoC demo path** — real broker integration arrives in H1.
"""


_DOCUMENT_STATUS_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {
        "content": {
            "application/json": {
                "examples": {
                    "validating": {
                        "summary": "Mid-flight — validation phase",
                        "value": {
                            "uploadId": "9f2a1b3c-7d4e-4f02-a8b1-1234567890ab",
                            "customerId": "cust-patel-ophthalmology",
                            "filename": "Patel_DEA_Certificate.pdf",
                            "contentType": "application/pdf",
                            "sizeBytes": 412_330,
                            "status": "validating",
                            "issues": [],
                            "createdAt": "2026-05-05T12:00:00Z",
                            "updatedAt": "2026-05-05T12:00:02Z",
                        },
                    },
                    "ready": {
                        "summary": "Terminal — passed validation",
                        "value": {
                            "uploadId": "9f2a1b3c-7d4e-4f02-a8b1-1234567890ab",
                            "customerId": "cust-patel-ophthalmology",
                            "filename": "Patel_DEA_Certificate.pdf",
                            "contentType": "application/pdf",
                            "sizeBytes": 412_330,
                            "status": "ready",
                            "issues": [],
                            "createdAt": "2026-05-05T12:00:00Z",
                            "updatedAt": "2026-05-05T12:00:05Z",
                        },
                    },
                    "issues_detected": {
                        "summary": "Terminal — filename trigger forced rejection",
                        "value": {
                            "uploadId": "deadbeef-0000-0000-0000-000000000000",
                            "customerId": "cust-patel-ophthalmology",
                            "filename": "tax_id_REJECT.pdf",
                            "contentType": "application/pdf",
                            "sizeBytes": 102_400,
                            "status": "issues_detected",
                            "issues": [
                                "Document scan unreadable on page 2",
                                "Required field missing: signature",
                            ],
                            "createdAt": "2026-05-05T12:00:00Z",
                            "updatedAt": "2026-05-05T12:00:05Z",
                        },
                    },
                }
            }
        }
    },
    404: {"description": "Upload not found (or not owned by caller)"},
    422: {
        "description": "upload_id failed path validation",
        "content": {
            "application/json": {
                "example": {
                    "detail": [
                        {
                            "type": "string_too_long",
                            "loc": ["path", "upload_id"],
                            "msg": "String should have at most 64 characters",
                            "input": "U" * 65,
                            "ctx": {"max_length": 64},
                        }
                    ]
                }
            }
        },
    },
}


@router.get(
    "/documents/{upload_id}",
    response_model=DocumentUploadResponse,
    description=_GET_DEMO_DESCRIPTION,
    responses=_DOCUMENT_STATUS_RESPONSES,
)
@requires("wizard.access")
@limiter.limit("60/minute")  # type: ignore[untyped-decorator]
async def get_document_status(
    request: Request,
    response: Response,
    user: CurrentUser,
    upload_id: str = Path(..., min_length=1, max_length=64),
) -> DocumentUploadResponse:
    # Evict here too — a session that uploads once and polls thereafter
    # never re-enters the upload path, so eviction would never run.
    now = _now_utc()
    _evict_expired(now)
    record = _UPLOAD_STORE.get(upload_id)
    # 404 (not 403) on ownership mismatch so we don't confirm the id exists
    # to a user who doesn't own it.
    if record is None or record.user_id != user.user_id:
        raise HTTPException(status_code=404, detail="Upload not found")
    status, issues = _compute_status(record, now)
    return _to_response(record, status, issues, now)
