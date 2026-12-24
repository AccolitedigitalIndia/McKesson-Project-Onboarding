"""Stores an uploaded document in Azure Blob Storage.

Layout, in the container ``mckesson-customer-documents`` (``DOCUMENT_STORAGE_CONTAINER``)::

    {tenant_uid}/{case_id}/{document_uid}/{safe_filename}

Only ids in the path. ``tenant_uid`` and ``case_id`` are the database ids of the customer's tenant
and of the onboarding case; ``document_uid`` is made here for each upload, so two files with the
same name never meet and a blob is never overwritten. ``safe_filename`` is the file's own name
cleaned to letters, digits, ``.``, ``_`` and ``-``; the name as the person typed it is kept in the
blob metadata.

Nothing creates the "folders": Blob Storage has none, the prefix appears with the first file. Only
the container must exist (one-time setup) and the app's identity needs ``Storage Blob Data
Contributor`` on it. Login is ``DefaultAzureCredential`` (managed identity / workload identity
when deployed, ``az login`` on a laptop): no key and no connection string anywhere.

Where the tenant and the case come from: never from the browser. The tenant is the one of the
customer the caller is allowed to use (`app.access` has already checked that), found by its
``tenant_code``; the case must exist and belong to that tenant, or the answer is 404 and nothing is
stored. The upload route calls `resolve_upload_target` first and `store_document` last, after the
type and size checks. The route scans a file before it is stored (``app.virus_scan``), so a stored
blob is marked ``scan_status=clean``; only the local fake scanner leaves it ``not_scanned``.

``DOCUMENT_STORAGE_BACKEND`` is ``azure`` (the default outside ``ENVIRONMENT=local``) or ``none``
(the default in local development: the upload then behaves as before and keeps no file). The app
refuses to start with ``none``, or without ``DOCUMENT_STORAGE_ACCOUNT_URL``, anywhere but local
(`app.boot_checks.assert_document_storage_configured`).

Logs carry ids, sizes and durations only: never a file name or content (ADR-0005).
"""

from __future__ import annotations

import asyncio
import os
import re
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import quote

from app.auth import is_development_env
from app.db.engine import get_sessionmaker, is_db_enabled
from app.logging import get_logger
from azure.core.exceptions import AzureError
from fastapi import HTTPException, UploadFile
from mckesson_db.constants import SYSTEM_USER_UID
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

log = get_logger(__name__)

DEFAULT_CONTAINER = "mckesson-customer-documents"
_TIERS = ("Hot", "Cool", "Cold")
_CHUNK = 256 * 1024
_MAX_NAME = 100
_UNAVAILABLE = "Document storage is unavailable right now. Please try again."


@dataclass(frozen=True)
class StorageSettings:
    account_url: str
    container: str
    tier: str


def storage_backend() -> str:
    backend = os.getenv("DOCUMENT_STORAGE_BACKEND", "").strip().lower()
    return backend or ("none" if is_development_env() else "azure")


def storage_settings() -> StorageSettings | None:
    """The settings, or None when storage is off. Read at each call, so tests see their own."""
    if storage_backend() == "none":
        return None
    account_url = os.getenv("DOCUMENT_STORAGE_ACCOUNT_URL", "").strip().rstrip("/")
    tier = os.getenv("DOCUMENT_STORAGE_BLOB_TIER", "").strip() or "Hot"
    return StorageSettings(
        account_url=account_url,
        container=os.getenv("DOCUMENT_STORAGE_CONTAINER", "").strip() or DEFAULT_CONTAINER,
        tier=tier,
    )


def settings_problem(settings: StorageSettings) -> str | None:
    """Why `settings` cannot be used, or None. Used by the start-up check."""
    if not settings.account_url.startswith("https://"):
        return "DOCUMENT_STORAGE_ACCOUNT_URL must be an https:// URL"
    if settings.tier not in _TIERS:
        return f"DOCUMENT_STORAGE_BLOB_TIER must be one of {', '.join(_TIERS)}"
    return None


# ── the path ─────────────────────────────────────────────────────────────────────────────────────


def safe_filename(name: str | None) -> str:
    """The file's name reduced to letters, digits, ``.``, ``_`` and ``-``, at most 100 characters.

    The extension is kept. A name with nothing usable in it becomes ``file``. A leading dot is
    removed so the blob is never a hidden file, and ``..`` can never appear.
    """
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", (name or "").replace("\\", "/").split("/")[-1])
    cleaned = re.sub(r"\.{2,}", ".", cleaned).lstrip(".")
    if len(cleaned) > _MAX_NAME:
        stem, dot, ext = cleaned.rpartition(".")
        ext = ext[:10] if dot else ""
        base = (stem if dot else cleaned)[: _MAX_NAME - len(ext) - (1 if ext else 0)]
        cleaned = f"{base}.{ext}" if ext else base
    return cleaned or "file"


def blob_path(tenant_uid: str, case_id: str, document_uid: str, filename: str | None) -> str:
    """``{tenant_uid}/{case_id}/{document_uid}/{safe_filename}``."""
    return f"{tenant_uid}/{case_id}/{document_uid}/{safe_filename(filename)}"


# ── which tenant and which case ──────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class UploadTarget:
    tenant_uid: str
    case_id: str


# The customer's tenant is the one its row is linked to (`customers.tenant_uid`, MK203_0001), never
# one worked out from the spelling of the customer code.
_TENANT_OF_CUSTOMER = text(
    "SELECT t.uid::text FROM customers c JOIN onboard.tenant t ON t.uid = c.tenant_uid "
    "WHERE c.customer_code = :customer AND t.status = 'active'"
)
# A case belongs to exactly one tenant (onboarding_case_uid_tenant_uid_uk).
_CASE_OF_TENANT = text(
    "SELECT 1 FROM runtime.onboarding_case "
    "WHERE uid = CAST(:case_id AS uuid) AND tenant_uid = CAST(:tenant_uid AS uuid)"
)


async def resolve_upload_target(
    customer_id: str | None, case_id: str | None
) -> UploadTarget | None:
    """The tenant and the case this upload belongs to, or None when storage is off.

    422 when `customer_id` or `case_id` is missing or not an id; 404 (which does not say which) when
    the customer has no tenant or the case is not one of that tenant's; 503 when the database is
    needed and cannot answer. The caller has already checked that the user may use `customer_id`.
    """
    settings = storage_settings()
    if settings is None:
        return None
    if not settings.account_url:  # this environment's storage is not set up yet (boot_checks)
        log.error("document_target_unavailable", reason="storage_not_configured")
        raise HTTPException(status_code=503, detail=_UNAVAILABLE)
    if not customer_id:
        raise HTTPException(status_code=422, detail="customer_id is required")
    if not case_id:
        raise HTTPException(status_code=422, detail="case_id is required")
    try:
        case_uid = str(uuid.UUID(case_id))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="case_id must be an id") from exc
    if not is_db_enabled():
        log.error("document_target_unavailable", reason="no_database")
        raise HTTPException(status_code=503, detail=_UNAVAILABLE)

    started = time.monotonic()
    try:
        async with get_sessionmaker()() as session:
            tenant = (
                await session.execute(_TENANT_OF_CUSTOMER, {"customer": customer_id})
            ).scalar()
            found = (
                tenant is not None
                and (
                    await session.execute(
                        _CASE_OF_TENANT, {"case_id": case_uid, "tenant_uid": tenant}
                    )
                ).first()
                is not None
            )
    except (SQLAlchemyError, OSError) as exc:
        log.error(
            "document_target_failed",
            error_type=type(exc).__name__,
            duration_ms=round((time.monotonic() - started) * 1000),
        )
        raise HTTPException(status_code=503, detail=_UNAVAILABLE) from exc
    if not found:
        log.warning("document_target_not_found", customer_id=customer_id, case_id=case_uid)
        raise HTTPException(status_code=404, detail="Case not found")
    return UploadTarget(tenant_uid=str(tenant), case_id=case_uid)


# ── the blob ─────────────────────────────────────────────────────────────────────────────────────


class BlobContainer(Protocol):
    """The part of `ContainerClient` used here (tests supply a fake)."""

    async def upload_blob(self, name: str, data: Any, **kwargs: Any) -> Any: ...

    async def delete_blob(self, blob: str, **kwargs: Any) -> Any: ...

    async def close(self) -> None: ...


_container: BlobContainer | None = None
_credential: Any = None


def set_container(container: BlobContainer | None) -> None:
    """Use `container` instead of a real one (tests); None forgets the current one."""
    global _container, _credential
    _container = container
    _credential = None


def _get_container(settings: StorageSettings) -> BlobContainer:
    """The shared container client, created on first use (needs the running event loop)."""
    global _container, _credential
    if _container is None:
        from azure.identity.aio import DefaultAzureCredential
        from azure.storage.blob.aio import ContainerClient

        _credential = DefaultAzureCredential()
        _container = ContainerClient(
            account_url=settings.account_url,
            container_name=settings.container,
            credential=_credential,
        )
    return _container


async def close_document_store() -> None:
    """Close the storage client at shutdown."""
    global _container, _credential
    container, credential = _container, _credential
    _container = _credential = None
    if container is not None:
        await container.close()
    if credential is not None:
        await credential.close()


async def _chunks(file: UploadFile) -> AsyncIterator[bytes]:
    """The file from the start, one chunk at a time: never the whole file in memory."""
    await file.seek(0)
    while True:
        chunk = await file.read(_CHUNK)
        if not chunk:
            break
        yield chunk


async def store_document(
    target: UploadTarget,
    file: UploadFile,
    *,
    size_bytes: int,
    content_type: str,
    filename: str | None,
    uploaded_by: str,
    customer_id: str | None,
    document_type: str | None = None,
    scanned: bool = False,
) -> str:
    """Upload `file` under `target`; returns the blob path. 503 if the upload fails.

    Call it only after the file passed every check.
    """
    settings = storage_settings()
    # The route calls this only when resolve_upload_target found a target, so settings exist; an
    # unusable setting is refused at start-up, and here it would be a 503, never a silent skip.
    if settings is None or settings_problem(settings) is not None:
        log.error("document_store_failed", reason="not_configured")
        raise HTTPException(status_code=503, detail=_UNAVAILABLE)
    document_uid = str(uuid.uuid4())
    path = blob_path(target.tenant_uid, target.case_id, document_uid, filename)
    # Blob metadata must be plain ASCII: the name as typed is percent-encoded.
    metadata = {
        "original_filename": quote((filename or "unnamed")[:200], safe=""),
        "uploaded_by": quote(uploaded_by, safe=""),
        "customer_id": quote(customer_id or "", safe=""),
        "document_type": quote(document_type or "", safe=""),
        # Honest label: "clean" only when ClamAV said so (never with the local fake scanner).
        "scan_status": "clean" if scanned else "not_scanned",
    }
    started = time.monotonic()
    try:
        from azure.storage.blob import ContentSettings, StandardBlobTier

        await _get_container(settings).upload_blob(
            path,
            _chunks(file),
            length=size_bytes,
            overwrite=False,
            standard_blob_tier=StandardBlobTier(settings.tier),
            content_settings=ContentSettings(content_type=content_type),
            metadata=metadata,
        )
    except (AzureError, OSError) as exc:
        # The class name only: SDK messages can hold the account URL and request headers.
        log.error(
            "document_store_failed",
            tenant_uid=target.tenant_uid,
            case_id=target.case_id,
            document_uid=document_uid,
            error_type=type(exc).__name__,
            duration_ms=round((time.monotonic() - started) * 1000),
        )
        raise HTTPException(status_code=503, detail=_UNAVAILABLE) from exc
    log.info(
        "document_stored",
        tenant_uid=target.tenant_uid,
        case_id=target.case_id,
        document_uid=document_uid,
        size_bytes=size_bytes,
        tier=settings.tier,
        duration_ms=round((time.monotonic() - started) * 1000),
    )
    return path


async def delete_document(path: str) -> None:
    """Remove a blob that must not stay (its database record could not be written).

    Best effort: a failure is logged, never raised: the caller is already answering an error.
    """
    settings = storage_settings()
    if settings is None:
        return
    try:
        await _get_container(settings).delete_blob(path)
    except (AzureError, OSError) as exc:
        log.error("document_cleanup_failed", error_type=type(exc).__name__)
    else:
        log.warning("document_cleaned_up", reason="record_failed")


# The record of an upload. A re-upload of the same document adds the next version and the earlier
# one stops being the current one (the data model: "a new upload adds a row").
# Two uploads of the same document at the same moment must not both take the next version number
# (the unique index onboarding_case_document_version would refuse the second): the second waits
# here until the first has committed, then reads the new maximum.
_LOCK_DOCUMENT = text(
    "SELECT pg_advisory_xact_lock(hashtextextended("
    "CAST(:case_id AS text) || ':' || CAST(:key AS text), 0))"
)
_RETIRE_PREVIOUS = text(
    "UPDATE runtime.onboarding_case_document SET is_current = false, "
    "updated_by = CAST(:by AS uuid) "
    "WHERE onboarding_case_uid = CAST(:case_id AS uuid) AND document_key = CAST(:key AS text) "
    "AND is_current"
)
_INSERT_DOCUMENT = text(
    "INSERT INTO runtime.onboarding_case_document (created_by, updated_by, tenant_uid, "
    "onboarding_case_uid, document_type_uid, document_type_version_uid, document_key, version_no, "
    "file_ref, file_size, content_type, sha256, uploaded_by, scan_status, validation_status) "
    "SELECT CAST(:by AS uuid), CAST(:by AS uuid), CAST(:tenant AS uuid), CAST(:case_id AS uuid), "
    "CAST(:type_uid AS uuid), CAST(:version_uid AS uuid), CAST(:key AS text), "
    "coalesce(max(version_no), 0) + 1, CAST(:file_ref AS text), CAST(:size AS bigint), "
    "CAST(:content_type AS text), CAST(:sha256 AS bytea), CAST(:uploaded_by AS text), "
    "CAST(:scan_status AS text), 'pending' FROM runtime.onboarding_case_document "
    "WHERE onboarding_case_uid = CAST(:case_id AS uuid) AND document_key = CAST(:key AS text) "
    "RETURNING uid, version_no"
)


async def record_document(
    target: UploadTarget,
    *,
    document_type: str,
    document_type_uid: uuid.UUID,
    version_uid: uuid.UUID,
    blob: str,
    size_bytes: int,
    content_type: str,
    sha256: bytes,
    uploaded_by: str,
    created_by: uuid.UUID | None,
    scanned: bool = False,
) -> int:
    """Record the stored file in ``runtime.onboarding_case_document``; returns its version number.

    The record says which rule version applied (``document_type_version_uid``) and keeps the blob
    path (``file_ref``), the size, the type and the SHA-256, so a re-upload of the same file can be
    told. ``scan_status`` is ``clean`` when ClamAV passed the file, else ``pending``. If the record
    cannot be
    written the blob is removed again and the answer is a 503: a file nobody can find is not kept.
    """
    started = time.monotonic()
    author = created_by or SYSTEM_USER_UID
    try:
        async with get_sessionmaker()() as session, session.begin():
            await session.execute(_LOCK_DOCUMENT, {"case_id": target.case_id, "key": document_type})
            await session.execute(
                _RETIRE_PREVIOUS,
                {"by": str(author), "case_id": target.case_id, "key": document_type},
            )
            row = (
                await session.execute(
                    _INSERT_DOCUMENT,
                    {
                        "by": str(author),
                        "tenant": target.tenant_uid,
                        "case_id": target.case_id,
                        "type_uid": str(document_type_uid),
                        "version_uid": str(version_uid),
                        "key": document_type,
                        "file_ref": blob,
                        "size": size_bytes,
                        "content_type": content_type,
                        "sha256": sha256,
                        "uploaded_by": uploaded_by,
                        "scan_status": "clean" if scanned else "pending",
                    },
                )
            ).one()
    except asyncio.CancelledError:
        # The client went away after the file was stored and before the record was committed: the
        # file would stay with nothing pointing at it. Remove it (shielded, so a second cancel
        # does not stop the clean-up), then let the cancellation go on.
        log.warning(
            "document_record_cancelled",
            tenant_uid=target.tenant_uid,
            case_id=target.case_id,
            document_type=document_type,
        )
        await asyncio.shield(delete_document(blob))
        raise
    except (SQLAlchemyError, OSError) as exc:
        log.error(
            "document_record_failed",
            tenant_uid=target.tenant_uid,
            case_id=target.case_id,
            document_type=document_type,
            error_type=type(exc).__name__,
            duration_ms=round((time.monotonic() - started) * 1000),
        )
        await delete_document(blob)
        raise HTTPException(status_code=503, detail=_UNAVAILABLE) from exc
    log.info(
        "document_recorded",
        tenant_uid=target.tenant_uid,
        case_id=target.case_id,
        document_type=document_type,
        document_uid=str(row[0]),
        version_no=row[1],
        duration_ms=round((time.monotonic() - started) * 1000),
    )
    return int(row[1])
