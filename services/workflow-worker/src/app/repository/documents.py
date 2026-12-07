"""The documents of an onboarding: ``runtime.onboarding_case_document``.

A document is kept by type. A new upload is a **new version** and the older one stops being
current; the scan and the check change the status of the current version. Nothing here logs a file
name or a value (ADR-0005): ids and counts only. No function commits.

TODO(upload): the file itself is not stored. ``file_ref`` is a placeholder, ``mock://<name>``, and
the size and the digest are those of the name. Real storage (a bucket, a virus scan before the
file is kept) replaces the mock.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.repository.intake import SYSTEM, CaseRef

MOCK_REF = "mock://"


@dataclass(frozen=True)
class DocumentRow:
    key: str
    version_no: int
    scan_status: str
    validation_status: str
    signed: bool
    file_name: str


class DocumentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def type_uid(self, key: str) -> uuid.UUID | None:
        row = (
            await self.session.execute(
                text("SELECT uid FROM config.document_type WHERE type_key = :k"), {"k": key}
            )
        ).first()
        return row[0] if row else None

    async def current(self, case_uid: uuid.UUID) -> list[DocumentRow]:
        rows = await self.session.execute(
            text(
                "SELECT document_key, version_no, scan_status, validation_status, "
                "signed_at IS NOT NULL, file_ref FROM runtime.onboarding_case_document "
                "WHERE onboarding_case_uid = :c AND is_current "
                "AND onboarding_case_account_uid IS NULL ORDER BY document_key"
            ),
            {"c": case_uid},
        )
        return [
            DocumentRow(r[0], r[1], r[2], r[3], r[4], r[5].removeprefix(MOCK_REF)) for r in rows
        ]

    async def add_version(
        self, case: CaseRef, key: str, type_uid: uuid.UUID, file_name: str, uploaded_by: str
    ) -> int:
        """The upload: a new current version, scan and check pending. Returns its number."""
        last = (
            await self.session.execute(
                text(
                    "SELECT max(version_no) FROM runtime.onboarding_case_document "
                    "WHERE onboarding_case_uid = :c AND document_key = :k "
                    "AND onboarding_case_account_uid IS NULL"
                ),
                {"c": case.uid, "k": key},
            )
        ).scalar_one()
        version = (last or 0) + 1
        await self.session.execute(
            text(
                "UPDATE runtime.onboarding_case_document SET is_current = false, "
                "updated_by = :sys WHERE onboarding_case_uid = :c AND document_key = :k "
                "AND onboarding_case_account_uid IS NULL AND is_current"
            ),
            {"sys": SYSTEM, "c": case.uid, "k": key},
        )
        await self.session.execute(
            text(
                "INSERT INTO runtime.onboarding_case_document (created_by, updated_by, "
                "tenant_uid, onboarding_case_uid, document_type_uid, document_key, version_no, "
                "file_ref, file_size, content_type, sha256, uploaded_by) VALUES (:sys, :sys, :t, "
                ":c, :type, :k, :n, :ref, 0, 'application/octet-stream', :sha, :by)"
            ),
            {
                "sys": SYSTEM,
                "t": case.tenant_uid,
                "c": case.uid,
                "type": type_uid,
                "k": key,
                "n": version,
                "ref": MOCK_REF + file_name,
                "sha": hashlib.sha256(file_name.encode()).digest(),
                "by": uploaded_by,
            },
        )
        return version

    async def set_status(
        self,
        case: CaseRef,
        key: str,
        *,
        scan: str | None = None,
        validation: str | None = None,
        reviewed_by: str | None = None,
    ) -> bool:
        """The scan or the check of the current version. False if there is no such document."""
        result = await self.session.execute(
            text(
                "UPDATE runtime.onboarding_case_document SET "
                "scan_status = coalesce(:scan, scan_status), "
                "validation_status = coalesce(:val, validation_status), "
                "reviewed_by = coalesce(:by, reviewed_by), "
                "reviewed_at = CASE WHEN CAST(:by AS text) IS NULL THEN reviewed_at "
                "ELSE now() END, "
                "updated_by = :sys WHERE onboarding_case_uid = :c AND document_key = :k "
                "AND onboarding_case_account_uid IS NULL AND is_current"
            ),
            {
                "scan": scan,
                "val": validation,
                "by": reviewed_by,
                "sys": SYSTEM,
                "c": case.uid,
                "k": key,
            },
        )
        return bool(result.rowcount)  # type: ignore[attr-defined]

    async def mark_signed(
        self, case: CaseRef, key: str, type_uid: uuid.UUID, signed_by: str
    ) -> None:
        """The document is signed (a DocuSign envelope completed): its current version is marked.

        A document that was never uploaded is made now: the signed form is the document, and it
        comes from DocuSign, so it is not scanned or checked here (scan clean, check passed).
        """
        marked = await self.session.execute(
            text(
                "UPDATE runtime.onboarding_case_document SET "
                "signed_at = coalesce(signed_at, now()), updated_by = :sys "
                "WHERE onboarding_case_uid = :c AND document_key = :k "
                "AND onboarding_case_account_uid IS NULL AND is_current RETURNING uid"
            ),
            {"sys": SYSTEM, "c": case.uid, "k": key},
        )
        if marked.first() is not None:
            return
        await self.add_received(case, key, type_uid, f"signed-{key}", signed_by)
        await self.session.execute(
            text(
                "UPDATE runtime.onboarding_case_document SET signed_at = now(), updated_by = :sys "
                "WHERE onboarding_case_uid = :c AND document_key = :k "
                "AND onboarding_case_account_uid IS NULL AND is_current"
            ),
            {"sys": SYSTEM, "c": case.uid, "k": key},
        )

    async def add_received(
        self, case: CaseRef, key: str, type_uid: uuid.UUID, file_name: str, received_from: str
    ) -> int:
        """A document that arrives from an outside system (a manufacturer's response, a signed
        form): a new current version, not scanned or checked here (scan clean, check passed)."""
        version = await self.add_version(case, key, type_uid, file_name, received_from)
        await self.session.execute(
            text(
                "UPDATE runtime.onboarding_case_document SET scan_status = 'clean', "
                "validation_status = 'passed', updated_by = :sys "
                "WHERE onboarding_case_uid = :c AND document_key = :k "
                "AND onboarding_case_account_uid IS NULL AND is_current"
            ),
            {"sys": SYSTEM, "c": case.uid, "k": key},
        )
        return version
