"""B1.4 document upload + polling.

Status is a pure function of (record, now), so we exercise progression
by mutating the record's `created_at` rather than sleeping. Forced
issues_detected path triggers off filename substring.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from app.limiter import limiter
from app.main import app
from app.routes import documents as documents_module
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def _clear_upload_store() -> Iterator[None]:
    documents_module._UPLOAD_STORE.clear()
    yield
    documents_module._UPLOAD_STORE.clear()


@pytest.fixture(autouse=True)
def _reset_limiter() -> Iterator[None]:
    # /documents/upload is capped at 10/min and the limiter is a module-
    # level singleton, so without this reset the 11th upload across the
    # session would 429. Mirrors test_rate_limit.py's local reset pattern.
    limiter.reset()
    yield
    limiter.reset()


def _upload_pdf(
    client: TestClient,
    headers: dict[str, str],
    *,
    filename: str = "license.pdf",
    customer_id: str | None = "cust-patel-ophthalmology",
    body: bytes = b"%PDF-1.4 stub",
) -> dict[str, object]:
    files = {"file": (filename, body, "application/pdf")}
    data: dict[str, str] = {}
    if customer_id is not None:
        data["customer_id"] = customer_id
    r = client.post("/documents/upload", headers=headers, files=files, data=data)
    assert r.status_code == 200, r.text
    return r.json()


def test_upload_returns_accepted_status(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(app) as client:
        body = _upload_pdf(client, mock_jwt_headers)
    assert body["status"] == "accepted"
    assert body["uploadId"].startswith("upl-")
    assert body["filename"] == "license.pdf"
    assert body["contentType"] == "application/pdf"
    assert body["sizeBytes"] > 0
    assert body["customerId"] == "cust-patel-ophthalmology"


def test_upload_rejects_unsupported_mime_type(mock_jwt_headers: dict[str, str]) -> None:
    files = {"file": ("evil.exe", b"MZ\x90\x00", "application/x-msdownload")}
    with TestClient(app) as client:
        r = client.post("/documents/upload", headers=mock_jwt_headers, files=files)
    assert r.status_code == 415
    detail = r.json()["detail"]
    assert "Unsupported media type" in detail
    # The reflected client-supplied content_type must NOT appear — keeps
    # crafted MIME values out of the response surface.
    assert "x-msdownload" not in detail


def test_upload_rejects_mime_spoof(mock_jwt_headers: dict[str, str]) -> None:
    # PE/Windows executable header sent with Content-Type: application/pdf.
    # MIME allowlist passes (pdf is allowed), but the magic-byte sniff
    # detects the mismatch and returns 415.
    files = {"file": ("evil.pdf", b"MZ\x90\x00\x03\x00\x00\x00stuff", "application/pdf")}
    with TestClient(app) as client:
        r = client.post("/documents/upload", headers=mock_jwt_headers, files=files)
    assert r.status_code == 415
    assert "do not match" in r.json()["detail"]


def test_upload_rejects_zero_byte_file(mock_jwt_headers: dict[str, str]) -> None:
    # Empty body has no signature — sniff returns None, mismatch fires.
    # Locks in the side effect of the spoof-detection check.
    files = {"file": ("empty.pdf", b"", "application/pdf")}
    with TestClient(app) as client:
        r = client.post("/documents/upload", headers=mock_jwt_headers, files=files)
    assert r.status_code == 415
    assert "do not match" in r.json()["detail"]


def test_upload_persists_sniffed_mime_for_jpeg(mock_jwt_headers: dict[str, str]) -> None:
    # Confirm a non-PDF accepted type also flows through the sniff path.
    jpeg_bytes = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01"
    files = {"file": ("logo.jpg", jpeg_bytes, "image/jpeg")}
    with TestClient(app) as client:
        r = client.post("/documents/upload", headers=mock_jwt_headers, files=files)
    assert r.status_code == 200
    assert r.json()["contentType"] == "image/jpeg"


def test_upload_rejects_oversized_file(mock_jwt_headers: dict[str, str]) -> None:
    payload = b"\x00" * (10_000_001)  # one byte over the 10 MB cap
    files = {"file": ("big.pdf", payload, "application/pdf")}
    with TestClient(app) as client:
        r = client.post("/documents/upload", headers=mock_jwt_headers, files=files)
    assert r.status_code == 413
    assert "MB limit" in r.json()["detail"]


def test_upload_requires_auth() -> None:
    files = {"file": ("license.pdf", b"%PDF", "application/pdf")}
    with TestClient(app) as client:
        r = client.post("/documents/upload", files=files)
    assert r.status_code == 401


def test_get_unknown_upload_id_returns_404(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(app) as client:
        r = client.get("/documents/upl-doesnotexist", headers=mock_jwt_headers)
    assert r.status_code == 404


def test_get_requires_auth() -> None:
    with TestClient(app) as client:
        r = client.get("/documents/upl-anything")
    assert r.status_code == 401


def test_state_progression_accepted_validating_ready(
    mock_jwt_headers: dict[str, str],
) -> None:
    with TestClient(app) as client:
        body = _upload_pdf(client, mock_jwt_headers, filename="w9.pdf")
        upload_id = body["uploadId"]

        # Just-uploaded → still in `accepted` window.
        r1 = client.get(f"/documents/{upload_id}", headers=mock_jwt_headers)
        assert r1.json()["status"] == "accepted"

        # Backdate created_at to land in the validating window (1.5–4s).
        record = documents_module._UPLOAD_STORE[upload_id]
        record.created_at = datetime.now(UTC) - timedelta(seconds=2)
        r2 = client.get(f"/documents/{upload_id}", headers=mock_jwt_headers)
        assert r2.json()["status"] == "validating"

        # Backdate further → ready terminal state.
        record.created_at = datetime.now(UTC) - timedelta(seconds=5)
        r3 = client.get(f"/documents/{upload_id}", headers=mock_jwt_headers)
        body3 = r3.json()
        assert body3["status"] == "ready"
        assert body3["issues"] == []


def test_filename_reject_trigger_forces_issues_detected(
    mock_jwt_headers: dict[str, str],
) -> None:
    with TestClient(app) as client:
        body = _upload_pdf(client, mock_jwt_headers, filename="contract_REJECT.pdf")
        upload_id = body["uploadId"]
        # During the validating window the trigger has not yet fired.
        record = documents_module._UPLOAD_STORE[upload_id]
        record.created_at = datetime.now(UTC) - timedelta(seconds=5)
        r = client.get(f"/documents/{upload_id}", headers=mock_jwt_headers)
    body_after = r.json()
    assert body_after["status"] == "issues_detected"
    assert len(body_after["issues"]) >= 1


def test_filename_invalid_trigger_forces_issues_detected(
    mock_jwt_headers: dict[str, str],
) -> None:
    with TestClient(app) as client:
        body = _upload_pdf(client, mock_jwt_headers, filename="scan_INVALID.pdf")
        upload_id = body["uploadId"]
        record = documents_module._UPLOAD_STORE[upload_id]
        record.created_at = datetime.now(UTC) - timedelta(seconds=5)
        r = client.get(f"/documents/{upload_id}", headers=mock_jwt_headers)
    body_after = r.json()
    assert body_after["status"] == "issues_detected"
    assert len(body_after["issues"]) >= 1


def test_upload_without_customer_id_is_allowed(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(app) as client:
        body = _upload_pdf(client, mock_jwt_headers, customer_id=None)
    assert body["customerId"] is None


def test_upload_rejects_overlong_customer_id(mock_jwt_headers: dict[str, str]) -> None:
    files = {"file": ("license.pdf", b"%PDF", "application/pdf")}
    data = {"customer_id": "c" * 65}  # one over the 64-char cap
    with TestClient(app) as client:
        r = client.post("/documents/upload", headers=mock_jwt_headers, files=files, data=data)
    assert r.status_code == 422


def test_upload_rejects_unknown_customer_id(mock_jwt_headers: dict[str, str]) -> None:
    # customer_id must match a fixture customer; freeform values are 422.
    # Pre-empts a user tagging an upload as belonging to someone else.
    files = {"file": ("license.pdf", b"%PDF-1.4 stub", "application/pdf")}
    data = {"customer_id": "cust-not-real"}
    with TestClient(app) as client:
        r = client.post("/documents/upload", headers=mock_jwt_headers, files=files, data=data)
    assert r.status_code == 422
    assert "Unknown customer_id" in r.json()["detail"]


def test_upload_truncates_overlong_filename(mock_jwt_headers: dict[str, str]) -> None:
    overlong = ("a" * 300) + ".pdf"
    with TestClient(app) as client:
        body = _upload_pdf(client, mock_jwt_headers, filename=overlong)
    assert len(body["filename"]) <= 255


def test_get_returns_404_for_other_users_upload(mock_jwt_headers: dict[str, str]) -> None:
    # Owning user uploads a record, then a different user tries to read it.
    # 404 (not 403) — per the security review we don't confirm existence.
    with TestClient(app) as client:
        body = _upload_pdf(client, mock_jwt_headers)
        upload_id = body["uploadId"]
        r = client.post("/auth/mock-token", json={"email": "alice@example.com"})
        r.raise_for_status()
        other_headers = {"Authorization": f"Bearer {r.json()['token']}"}
        r2 = client.get(f"/documents/{upload_id}", headers=other_headers)
    assert r2.status_code == 404


def test_evicts_records_older_than_ttl(mock_jwt_headers: dict[str, str]) -> None:
    # Eviction runs at upload time. Backdate one record past the TTL, then
    # trigger eviction by uploading another — the stale record should be gone.
    with TestClient(app) as client:
        body = _upload_pdf(client, mock_jwt_headers, filename="old.pdf")
        old_id = str(body["uploadId"])
        documents_module._UPLOAD_STORE[old_id].created_at = datetime.now(UTC) - timedelta(hours=2)
        _upload_pdf(client, mock_jwt_headers, filename="fresh.pdf")
    assert old_id not in documents_module._UPLOAD_STORE


def test_get_evicts_then_returns_404_for_expired_record(
    mock_jwt_headers: dict[str, str],
) -> None:
    # Upload-once-then-poll-forever sessions still shed stale records —
    # eviction also runs at poll time, not just upload time.
    with TestClient(app) as client:
        body = _upload_pdf(client, mock_jwt_headers, filename="stale.pdf")
        upload_id = str(body["uploadId"])
        documents_module._UPLOAD_STORE[upload_id].created_at = datetime.now(UTC) - timedelta(
            hours=2
        )
        r = client.get(f"/documents/{upload_id}", headers=mock_jwt_headers)
    assert r.status_code == 404
    assert upload_id not in documents_module._UPLOAD_STORE
