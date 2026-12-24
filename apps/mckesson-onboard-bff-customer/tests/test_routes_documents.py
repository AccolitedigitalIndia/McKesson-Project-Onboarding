"""B1.4 document upload + polling.

Status is a pure function of (record, now), so we exercise progression
by mutating the record's `created_at` rather than sleeping. Forced
issues_detected path triggers off filename substring.
"""

from __future__ import annotations

import uuid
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


def test_the_customer_is_checked_before_the_document_type_is_looked_up(
    monkeypatch: pytest.MonkeyPatch, mock_jwt_headers: dict[str, str]
) -> None:
    """A caller who may not use this customer gets the 404 for it, never the 422/503 of the
    document type: the answer must not reveal which types exist or have a published rule."""
    from fastapi import HTTPException

    async def refused(customer_id: str, user: object) -> None:
        raise HTTPException(status_code=404, detail="Customer not found")

    looked_up: list[str | None] = []

    async def must_not_run(document_type: str | None) -> None:
        looked_up.append(document_type)
        raise HTTPException(status_code=422, detail="Unknown document_type")

    monkeypatch.setattr(documents_module, "require_customer_access", refused)
    monkeypatch.setattr(documents_module, "upload_rule_for", must_not_run)
    files = {"file": ("license.pdf", b"%PDF-1.4 stub", "application/pdf")}
    data = {"customer_id": "cust-someone-else", "document_type": "no_such_type"}
    with TestClient(app) as client:
        r = client.post("/documents/upload", headers=mock_jwt_headers, files=files, data=data)
    assert r.status_code == 404
    assert looked_up == []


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


def test_get_returns_404_for_other_users_upload(
    mock_jwt_headers: dict[str, str], mock_other_user_headers: dict[str, str]
) -> None:
    # Owning user uploads a record, then a different user tries to read it.
    # 404 (not 403) — per the security review we don't confirm existence.
    with TestClient(app) as client:
        body = _upload_pdf(client, mock_jwt_headers)
        upload_id = body["uploadId"]
        r2 = client.get(f"/documents/{upload_id}", headers=mock_other_user_headers)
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


# ---------------------------------------------------------------------------
# MK2-03-02: the limits are saved settings, not constants. The server checks the same rules the
# browser was given (GET /settings/document-upload), because a browser check can be bypassed.
# ---------------------------------------------------------------------------


def _saved_rules(
    monkeypatch: pytest.MonkeyPatch, *, max_file_bytes: int, content_types: tuple[str, ...]
) -> list[str | None]:
    """Replace the rule lookup. Returns the document types it was asked for."""
    from app.settings_store import UploadRule
    from mckesson_db.portal_settings import DocumentRule, rule_regex

    rule = DocumentRule(
        type_key="w_9",
        name="W-9",
        version_no=4,
        max_file_bytes=max_file_bytes,
        content_type_rule=rule_regex(content_types),
    )
    asked: list[str | None] = []

    async def fake(document_type: str | None) -> UploadRule:
        asked.append(document_type)
        return UploadRule(rule=rule)

    monkeypatch.setattr(documents_module, "upload_rule_for", fake)
    return asked


def test_the_rule_is_looked_up_by_the_document_type_of_the_upload(
    monkeypatch: pytest.MonkeyPatch, mock_jwt_headers: dict[str, str]
) -> None:
    asked = _saved_rules(monkeypatch, max_file_bytes=1_000_000, content_types=("application/pdf",))
    with TestClient(app) as client:
        r = client.post(
            "/documents/upload",
            headers=mock_jwt_headers,
            data={"document_type": "w_9"},
            files={"file": ("a.pdf", b"%PDF-1.4 stub", "application/pdf")},
        )
    assert r.status_code == 200, r.text
    assert asked == ["w_9"]


def test_a_type_with_no_published_rule_refuses_the_upload(
    monkeypatch: pytest.MonkeyPatch, mock_jwt_headers: dict[str, str]
) -> None:
    from fastapi import HTTPException

    async def refuse(document_type: str | None) -> None:
        raise HTTPException(
            status_code=503, detail="Upload rules for this document type are not configured"
        )

    monkeypatch.setattr(documents_module, "upload_rule_for", refuse)
    with TestClient(app) as client:
        r = client.post(
            "/documents/upload",
            headers=mock_jwt_headers,
            data={"document_type": "tddd_license"},
            files={"file": ("a.pdf", b"%PDF-1.4 stub", "application/pdf")},
        )
    assert r.status_code == 503


def test_upload_follows_the_saved_largest_file(
    monkeypatch: pytest.MonkeyPatch, mock_jwt_headers: dict[str, str]
) -> None:
    _saved_rules(monkeypatch, max_file_bytes=100, content_types=("application/pdf",))
    with TestClient(app) as client:
        ok = client.post(
            "/documents/upload",
            headers=mock_jwt_headers,
            files={"file": ("a.pdf", b"%PDF-" + b"0" * 95, "application/pdf")},
            data={"document_type": "w_9"},
        )
        too_big = client.post(
            "/documents/upload",
            headers=mock_jwt_headers,
            files={"file": ("b.pdf", b"%PDF-" + b"0" * 96, "application/pdf")},
            data={"document_type": "w_9"},
        )
    assert ok.status_code == 200, ok.text  # exactly the limit is allowed
    assert too_big.status_code == 413
    assert too_big.json()["detail"] == "File exceeds 100 bytes limit"


def test_upload_follows_the_saved_allowed_types(
    monkeypatch: pytest.MonkeyPatch, mock_jwt_headers: dict[str, str]
) -> None:
    # PDF is no longer allowed: a real PDF is refused, and the message names what is allowed.
    _saved_rules(monkeypatch, max_file_bytes=1_000_000, content_types=("image/png",))
    with TestClient(app) as client:
        refused = client.post(
            "/documents/upload",
            headers=mock_jwt_headers,
            files={"file": ("a.pdf", b"%PDF-1.4 stub", "application/pdf")},
            data={"document_type": "w_9"},
        )
        png = client.post(
            "/documents/upload",
            headers=mock_jwt_headers,
            files={"file": ("a.png", b"\x89PNG\r\n\x1a\n0000", "image/png")},
            data={"document_type": "w_9"},
        )
    assert refused.status_code == 415
    assert refused.json()["detail"] == "Unsupported media type. Allowed: PNG."
    assert png.status_code == 200, png.text


def test_the_server_still_checks_the_contents_against_the_saved_type(
    monkeypatch: pytest.MonkeyPatch, mock_jwt_headers: dict[str, str]
) -> None:
    # An allowed type is not enough: a file that only claims to be a PNG is still refused.
    _saved_rules(monkeypatch, max_file_bytes=1_000_000, content_types=("image/png",))
    with TestClient(app) as client:
        r = client.post(
            "/documents/upload",
            headers=mock_jwt_headers,
            files={"file": ("evil.png", b"MZ\x90\x00 not a png", "image/png")},
            data={"document_type": "w_9"},
        )
    assert r.status_code == 415
    assert "do not match" in r.json()["detail"]


@pytest.mark.parametrize(
    ("size", "label"),
    [
        (10_000_000, "10 MB"),
        (2_000_000, "2 MB"),
        (500_000, "500 KB"),
        (1_500, "1500 bytes"),
        (100, "100 bytes"),
    ],
)
def test_the_limit_is_worded_the_way_a_person_reads_it(size: int, label: str) -> None:
    assert documents_module._size_label(size) == label


# --- virus scan (MK2-03-02 AC3) -------------------------------------------------------------------


def _scan_says(monkeypatch: pytest.MonkeyPatch, status: int, detail: object) -> list[int]:
    """Make the scan refuse with `status`; returns the sizes it was asked to scan."""
    from fastapi import HTTPException

    asked: list[int] = []

    async def refuse(file: object, size_bytes: int, transport: object = None) -> None:
        asked.append(size_bytes)
        raise HTTPException(status_code=status, detail=detail)

    monkeypatch.setattr(documents_module, "scan_upload", refuse)
    return asked


def test_an_infected_file_is_refused_and_not_stored(
    monkeypatch: pytest.MonkeyPatch, mock_jwt_headers: dict[str, str]
) -> None:
    asked = _scan_says(monkeypatch, 422, {"code": "file_infected", "message": "no"})
    with TestClient(app) as client:
        response = client.post(
            "/documents/upload",
            headers=mock_jwt_headers,
            files={"file": ("a.pdf", b"%PDF-1.4 stub", "application/pdf")},
        )
    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "file_infected"
    assert asked  # the scan ran
    assert not documents_module._UPLOAD_STORE  # nothing was accepted


def test_a_scan_that_could_not_run_refuses_the_file(
    monkeypatch: pytest.MonkeyPatch, mock_jwt_headers: dict[str, str]
) -> None:
    _scan_says(monkeypatch, 503, "File scanning is unavailable right now. Please try again.")
    with TestClient(app) as client:
        response = client.post(
            "/documents/upload",
            headers=mock_jwt_headers,
            files={"file": ("a.pdf", b"%PDF-1.4 stub", "application/pdf")},
        )
    assert response.status_code == 503
    assert not documents_module._UPLOAD_STORE


def test_the_scan_runs_after_the_type_and_size_checks(
    monkeypatch: pytest.MonkeyPatch, mock_jwt_headers: dict[str, str]
) -> None:
    asked = _scan_says(monkeypatch, 503, "x")
    _saved_rules(monkeypatch, max_file_bytes=10, content_types=("application/pdf",))
    with TestClient(app) as client:
        too_big = client.post(
            "/documents/upload",
            headers=mock_jwt_headers,
            data={"document_type": "w_9"},
            files={"file": ("a.pdf", b"%PDF-" + b"0" * 50, "application/pdf")},
        )
        wrong_type = client.post(
            "/documents/upload",
            headers=mock_jwt_headers,
            data={"document_type": "w_9"},
            files={"file": ("a.png", b"\x89PNG\r\n\x1a\n", "image/png")},
        )
    assert too_big.status_code == 413
    assert wrong_type.status_code == 415
    assert asked == []  # a file that failed an earlier check is never sent to the scanner


@pytest.mark.parametrize(("environment", "expected"), [("dev", 200), ("local", 503)])
def test_without_a_scanner_only_an_unstored_file_in_a_deployed_env_is_let_through(
    monkeypatch: pytest.MonkeyPatch,
    mock_jwt_headers: dict[str, str],
    environment: str,
    expected: int,
) -> None:
    with TestClient(app) as client:
        monkeypatch.setenv("ENVIRONMENT", environment)
        monkeypatch.setenv("SCAN_BACKEND", "clamav")
        monkeypatch.delenv("SCAN_SERVICE_URL", raising=False)
        response = client.post(
            "/documents/upload",
            headers=mock_jwt_headers,
            files={"file": ("a.pdf", b"%PDF-1.4 stub", "application/pdf")},
        )
    assert response.status_code == expected


def _storage_target(monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
    """Give the upload a place to be stored; returns what the store and record calls were told."""
    from app.document_storage import UploadTarget
    from app.settings_store import UploadRule
    from mckesson_db.portal_settings import DocumentRule, rule_regex

    rule = DocumentRule(
        type_key="w_9",
        name="W-9",
        version_no=1,
        max_file_bytes=1_000_000,
        content_type_rule=rule_regex(("application/pdf",)),
    )
    seen: dict[str, object] = {}

    async def rules(document_type: str | None) -> UploadRule:
        return UploadRule(rule=rule, document_type_uid=uuid.uuid4(), version_uid=uuid.uuid4())

    async def target(customer_id: str | None, case_id: str | None) -> UploadTarget:
        return UploadTarget(tenant_uid=str(uuid.uuid4()), case_id=str(uuid.uuid4()))

    async def store(*args: object, **kwargs: object) -> str:
        seen["stored"] = kwargs["scanned"]
        return "path"

    async def record(*args: object, **kwargs: object) -> int:
        seen["recorded"] = kwargs["scanned"]
        return 1

    monkeypatch.setattr(documents_module, "upload_rule_for", rules)
    monkeypatch.setattr(documents_module, "resolve_upload_target", target)
    monkeypatch.setattr(documents_module, "store_document", store)
    monkeypatch.setattr(documents_module, "record_document", record)
    return seen


def _upload_for_a_case(headers: dict[str, str], client: TestClient) -> int:
    return client.post(
        "/documents/upload",
        headers=headers,
        data={"document_type": "w_9", "case_id": str(uuid.uuid4())},
        files={"file": ("a.pdf", b"%PDF-1.4 stub", "application/pdf")},
    ).status_code


def test_a_file_to_be_stored_is_refused_when_there_is_no_scanner(
    monkeypatch: pytest.MonkeyPatch, mock_jwt_headers: dict[str, str]
) -> None:
    seen = _storage_target(monkeypatch)
    with TestClient(app) as client:
        monkeypatch.setenv("ENVIRONMENT", "dev")
        monkeypatch.setenv("SCAN_BACKEND", "clamav")
        monkeypatch.delenv("SCAN_SERVICE_URL", raising=False)
        assert _upload_for_a_case(mock_jwt_headers, client) == 503
    assert seen == {}


@pytest.mark.parametrize("scanned", [True, False])
def test_the_stored_file_and_its_record_are_told_whether_it_was_scanned(
    monkeypatch: pytest.MonkeyPatch, mock_jwt_headers: dict[str, str], scanned: bool
) -> None:
    seen = _storage_target(monkeypatch)

    async def scan(file: object, size_bytes: int) -> bool:
        return scanned

    monkeypatch.setattr(documents_module, "scan_upload", scan)
    with TestClient(app) as client:
        assert _upload_for_a_case(mock_jwt_headers, client) == 200
    assert seen == {"stored": scanned, "recorded": scanned}
