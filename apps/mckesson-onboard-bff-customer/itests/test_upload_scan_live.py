"""The upload order against a real scanner: type, size and contents first, then scan, then store.

Needs the scan-service on http://localhost:8011 with ClamAV behind it (see
services/mckesson-onboard-scan-service/README.md). Skipped when none answers. Document storage and
the database are replaced by stand-ins, so the test can show whether a file would have been stored.

    poetry run pytest itests/test_upload_scan_live.py -s -q
"""

from __future__ import annotations

import io
import os
import uuid
import zipfile

import httpx
import pytest
from app.document_storage import UploadTarget
from app.main import app
from app.routes import documents
from app.settings_store import UploadRule
from fastapi.testclient import TestClient
from mckesson_db.portal_settings import DocumentRule, rule_regex

SCANNER = os.getenv("LIVE_SCAN_SERVICE_URL", "http://localhost:8011")
# The public placeholder from the scan-service .env.local, unless told otherwise.
KEY = os.getenv("LIVE_SCAN_SERVICE_API_KEY", "local-dev-scan-key-not-a-secret")
PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
# The harmless antivirus test string, in two parts so this source file is not itself flagged.
EICAR = rb"X5O!P%@AP[4\PZX54(P^)7CC)7}$EICAR-STANDARD-" + rb"ANTIVIRUS-TEST-FILE!$H+H*"


def _zip(content: bytes) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("a.txt", content)
    return buffer.getvalue()


# name, contents, declared type, scanner address, expected status, scanned?, stored?
CASES = [
    ("wrong type", b"hello", "text/plain", SCANNER, 415, False, False),
    ("too big (over 1 MB)", b"%PDF-" + b"0" * 1_100_000, PDF, SCANNER, 413, False, False),
    ("not really a PDF", b"hello", PDF, SCANNER, 415, False, False),
    ("clean PDF", b"%PDF-1.4 hello", PDF, SCANNER, 200, True, True),
    ("test virus", _zip(EICAR), DOCX, SCANNER, 422, True, False),
    ("scanner down", b"%PDF-1.4 hello", PDF, "http://localhost:1", 503, True, False),
]


@pytest.fixture(autouse=True)
def _need_scanner() -> None:
    try:
        httpx.get(f"{SCANNER}/health", timeout=3).raise_for_status()
    except httpx.HTTPError:
        pytest.skip(f"no scan-service at {SCANNER}")


@pytest.mark.parametrize(
    ("name", "content", "mime", "scanner", "status", "scanned", "stored"),
    CASES,
    ids=[case[0] for case in CASES],
)
def test_upload_order(
    monkeypatch: pytest.MonkeyPatch,
    mock_jwt_headers: dict[str, str],
    name: str,
    content: bytes,
    mime: str,
    scanner: str,
    status: int,
    scanned: bool,
    stored: bool,
) -> None:
    calls: list[str] = []
    real_scan = documents.scan_upload
    rule = DocumentRule(
        type_key="w_9",
        name="W-9",
        version_no=1,
        max_file_bytes=1_000_000,
        content_type_rule=rule_regex((PDF, DOCX)),
    )

    async def rules(document_type: str | None) -> UploadRule:
        return UploadRule(rule=rule, document_type_uid=uuid.uuid4(), version_uid=uuid.uuid4())

    async def target(customer_id: str | None, case_id: str | None) -> UploadTarget:
        return UploadTarget(tenant_uid=str(uuid.uuid4()), case_id=str(uuid.uuid4()))

    async def scan(file: object, size_bytes: int) -> bool:
        calls.append("scan")
        return await real_scan(file, size_bytes)

    async def store(*args: object, **kwargs: object) -> str:
        calls.append("store")
        return "stand-in/path"

    async def record(*args: object, **kwargs: object) -> int:
        return 1

    monkeypatch.setattr(documents, "upload_rule_for", rules)
    monkeypatch.setattr(documents, "resolve_upload_target", target)
    monkeypatch.setattr(documents, "scan_upload", scan)
    monkeypatch.setattr(documents, "store_document", store)
    monkeypatch.setattr(documents, "record_document", record)

    with TestClient(app) as client:
        monkeypatch.setenv("SCAN_BACKEND", "clamav")
        monkeypatch.setenv("SCAN_SERVICE_URL", scanner)
        monkeypatch.setenv("SCAN_SERVICE_API_KEY", KEY)
        response = client.post(
            "/documents/upload",
            headers=mock_jwt_headers,
            data={"document_type": "w_9", "case_id": str(uuid.uuid4())},
            files={"file": ("file", content, mime)},
        )

    print(
        f"\nRESULT {name:<22} status={response.status_code} "
        f"scanned={'scan' in calls} stored={'store' in calls}"
    )
    assert response.status_code == status
    assert ("scan" in calls) is scanned
    assert ("store" in calls) is stored
