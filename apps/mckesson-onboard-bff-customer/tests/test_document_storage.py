"""Document storage (Azure Blob): the path, the tenant and case lookup, the upload, the routes."""

from __future__ import annotations

import io
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from app import document_storage as ds
from app.boot_checks import assert_document_storage_configured
from app.document_storage import (
    UploadTarget,
    blob_path,
    resolve_upload_target,
    safe_filename,
    store_document,
)
from app.limiter import limiter
from app.main import app
from app.routes import documents as documents_module
from azure.core.exceptions import ServiceRequestError
from fastapi import HTTPException, UploadFile
from fastapi.testclient import TestClient

TENANT = "11111111-1111-1111-1111-111111111111"
CASE = "22222222-2222-2222-2222-222222222222"
CUSTOMER = "cust-patel-ophthalmology"
PDF = b"%PDF-1.4 stub"


@pytest.fixture(autouse=True)
def _reset() -> Iterator[None]:
    documents_module._UPLOAD_STORE.clear()
    limiter.reset()
    yield
    ds.set_container(None)
    documents_module._UPLOAD_STORE.clear()
    limiter.reset()


class FakeContainer:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.uploads: list[dict[str, Any]] = []
        self.deleted: list[str] = []
        self.closed = False

    async def upload_blob(self, name: str, data: Any, **kwargs: Any) -> None:
        if self.error is not None:
            raise self.error
        body = b""
        async for chunk in data:
            body += chunk
        self.uploads.append({"name": name, "body": body, **kwargs})

    async def delete_blob(self, blob: str, **kwargs: Any) -> None:
        self.deleted.append(blob)

    async def close(self) -> None:
        self.closed = True


class FakeSession:
    """Answers the two lookups: the customer's tenant, and whether the case is that tenant's."""

    def __init__(self, tenant: str | None, case_found: bool) -> None:
        self.tenant, self.case_found = tenant, case_found
        self.asked: list[dict[str, Any]] = []

    async def __aenter__(self) -> FakeSession:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    async def execute(self, statement: Any, params: dict[str, Any]) -> Any:
        self.asked.append(params)
        sql = str(statement)
        outer = self

        class Result:
            def scalar(self) -> str | None:
                return outer.tenant

            def first(self) -> tuple[int] | None:
                return (1,) if outer.case_found else None

        assert ("c.tenant_uid" in sql) or ("onboarding_case" in sql)
        return Result()


def _db(
    monkeypatch: pytest.MonkeyPatch, tenant: str | None = TENANT, case: bool = True
) -> FakeSession:
    session = FakeSession(tenant, case)
    monkeypatch.setattr(ds, "is_db_enabled", lambda: True)
    monkeypatch.setattr(ds, "get_sessionmaker", lambda: lambda: session)
    return session


def _azure(monkeypatch: pytest.MonkeyPatch, tier: str = "Hot") -> None:
    monkeypatch.setenv("DOCUMENT_STORAGE_BACKEND", "azure")
    monkeypatch.setenv("DOCUMENT_STORAGE_ACCOUNT_URL", "https://acct.blob.core.windows.net")
    monkeypatch.setenv("DOCUMENT_STORAGE_BLOB_TIER", tier)


# ── the path ─────────────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("license.pdf", "license.pdf"),
        ("Patel DEA Certificate (2).pdf", "Patel_DEA_Certificate_2_.pdf"),
        ("../../etc/passwd", "passwd"),
        ("C:\\Users\\x\\scan.pdf", "scan.pdf"),
        ("..hidden..pdf", "hidden.pdf"),
        ("résumé.pdf", "r_sum_.pdf"),
        ("", "file"),
        (None, "file"),
        ("///", "file"),
        ("   ", "_"),
    ],
)
def test_safe_filename(name: str | None, expected: str) -> None:
    assert safe_filename(name) == expected


def test_a_long_name_is_cut_but_keeps_its_extension() -> None:
    cleaned = safe_filename("a" * 300 + ".pdf")
    assert len(cleaned) <= 100
    assert cleaned.endswith(".pdf")


def test_the_path_is_tenant_case_document_filename() -> None:
    assert (
        blob_path(TENANT, CASE, "doc-1", "License 1.pdf") == f"{TENANT}/{CASE}/doc-1/License_1.pdf"
    )


# ── settings ─────────────────────────────────────────────────────────────────────────────────────


def test_storage_is_off_locally_and_on_elsewhere(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DOCUMENT_STORAGE_BACKEND", raising=False)
    monkeypatch.setenv("ENVIRONMENT", "local")
    assert ds.storage_settings() is None
    monkeypatch.setenv("ENVIRONMENT", "dev")
    settings = ds.storage_settings()
    assert settings is not None
    assert settings.container == "mckesson-customer-documents"
    assert settings.tier == "Hot"


def test_boot_check_needs_azure_and_an_https_account(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    assert_document_storage_configured()  # the autouse settings are complete

    monkeypatch.setenv("DOCUMENT_STORAGE_BACKEND", "none")
    with pytest.raises(RuntimeError, match="DOCUMENT_STORAGE_BACKEND"):
        assert_document_storage_configured()
    monkeypatch.delenv("DOCUMENT_STORAGE_BACKEND")
    monkeypatch.delenv("DOCUMENT_STORAGE_ACCOUNT_URL")
    assert_document_storage_configured()  # not set up yet: the app starts, an upload is a 503
    monkeypatch.setenv("DOCUMENT_STORAGE_ACCOUNT_URL", "http://insecure")
    with pytest.raises(RuntimeError, match="https"):
        assert_document_storage_configured()
    monkeypatch.setenv("DOCUMENT_STORAGE_ACCOUNT_URL", "https://acct.blob.core.windows.net")
    monkeypatch.setenv("DOCUMENT_STORAGE_BLOB_TIER", "Archive")
    with pytest.raises(RuntimeError, match="TIER"):
        assert_document_storage_configured()


def test_boot_check_is_off_locally(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.delenv("DOCUMENT_STORAGE_ACCOUNT_URL")
    assert_document_storage_configured()


# ── which tenant, which case ─────────────────────────────────────────────────────────────────────


async def test_no_target_when_storage_is_off() -> None:
    assert await resolve_upload_target(None, None) is None


async def test_the_target_is_the_customers_tenant_and_the_case(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _azure(monkeypatch)
    session = _db(monkeypatch)
    target = await resolve_upload_target(CUSTOMER, CASE.upper())
    assert target == UploadTarget(tenant_uid=TENANT, case_id=CASE)
    assert session.asked[0] == {"customer": CUSTOMER}
    assert session.asked[1] == {"case_id": CASE, "tenant_uid": TENANT}


@pytest.mark.parametrize(
    ("customer", "case", "detail"),
    [(None, CASE, "customer_id"), (CUSTOMER, None, "case_id"), (CUSTOMER, "nope", "an id")],
)
async def test_a_missing_or_bad_id_is_422(
    monkeypatch: pytest.MonkeyPatch, customer: str | None, case: str | None, detail: str
) -> None:
    _azure(monkeypatch)
    _db(monkeypatch)
    with pytest.raises(HTTPException) as caught:
        await resolve_upload_target(customer, case)
    assert caught.value.status_code == 422
    assert detail in str(caught.value.detail)


@pytest.mark.parametrize(("tenant", "case_found"), [(None, True), (TENANT, False)])
async def test_an_unknown_tenant_or_another_tenants_case_is_404(
    monkeypatch: pytest.MonkeyPatch, tenant: str | None, case_found: bool
) -> None:
    _azure(monkeypatch)
    _db(monkeypatch, tenant=tenant, case=case_found)
    with pytest.raises(HTTPException) as caught:
        await resolve_upload_target(CUSTOMER, str(uuid.uuid4()))
    assert caught.value.status_code == 404
    assert caught.value.detail == "Case not found"  # the same answer for both


async def test_storage_with_no_account_is_503(monkeypatch: pytest.MonkeyPatch) -> None:
    _azure(monkeypatch)
    monkeypatch.delenv("DOCUMENT_STORAGE_ACCOUNT_URL")
    session = _db(monkeypatch)
    with pytest.raises(HTTPException) as caught:
        await resolve_upload_target(CUSTOMER, CASE)
    assert caught.value.status_code == 503
    assert not session.asked


async def test_no_database_is_503(monkeypatch: pytest.MonkeyPatch) -> None:
    _azure(monkeypatch)
    monkeypatch.setattr(ds, "is_db_enabled", lambda: False)
    with pytest.raises(HTTPException) as caught:
        await resolve_upload_target(CUSTOMER, CASE)
    assert caught.value.status_code == 503


# ── the upload ───────────────────────────────────────────────────────────────────────────────────


def _file() -> UploadFile:
    return UploadFile(file=io.BytesIO(PDF), filename="Patel DEA.pdf")


async def test_the_file_is_stored_under_the_path(monkeypatch: pytest.MonkeyPatch) -> None:
    _azure(monkeypatch, tier="Cool")
    container = FakeContainer()
    ds.set_container(container)

    path = await store_document(
        UploadTarget(TENANT, CASE),
        _file(),
        size_bytes=len(PDF),
        content_type="application/pdf",
        filename="Patel DEA.pdf",
        uploaded_by="user-1",
        customer_id=CUSTOMER,
    )

    tenant, case, document, name = path.split("/")
    assert (tenant, case, name) == (TENANT, CASE, "Patel_DEA.pdf")
    uuid.UUID(document)
    sent = container.uploads[0]
    assert sent["name"] == path
    assert sent["body"] == PDF
    assert sent["length"] == len(PDF)
    assert sent["overwrite"] is False  # a blob is never replaced
    assert sent["standard_blob_tier"].value == "Cool"
    assert sent["content_settings"].content_type == "application/pdf"
    assert sent["metadata"]["original_filename"] == "Patel%20DEA.pdf"
    assert sent["metadata"]["scan_status"] == "not_scanned"


async def test_two_uploads_of_the_same_name_get_different_paths(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _azure(monkeypatch)
    ds.set_container(FakeContainer())
    paths = {
        await store_document(
            UploadTarget(TENANT, CASE),
            _file(),
            size_bytes=len(PDF),
            content_type="application/pdf",
            filename="a.pdf",
            uploaded_by="u",
            customer_id=CUSTOMER,
        )
        for _ in range(2)
    }
    assert len(paths) == 2


async def test_a_storage_failure_is_503(monkeypatch: pytest.MonkeyPatch) -> None:
    _azure(monkeypatch)
    ds.set_container(FakeContainer(error=ServiceRequestError("boom https://acct.blob...")))
    with pytest.raises(HTTPException) as caught:
        await store_document(
            UploadTarget(TENANT, CASE),
            _file(),
            size_bytes=len(PDF),
            content_type="application/pdf",
            filename="a.pdf",
            uploaded_by="u",
            customer_id=CUSTOMER,
        )
    assert caught.value.status_code == 503
    assert "acct" not in str(caught.value.detail)


async def test_closing_closes_the_client(monkeypatch: pytest.MonkeyPatch) -> None:
    container = FakeContainer()
    ds.set_container(container)
    await ds.close_document_store()
    assert container.closed


# ── through the upload route ─────────────────────────────────────────────────────────────────────


def _post(client: TestClient, headers: dict[str, str], **form: str) -> Any:
    return client.post(
        "/documents/upload",
        headers=headers,
        files={"file": ("Patel DEA.pdf", PDF, "application/pdf")},
        data=form,
    )


def _route_env(monkeypatch: pytest.MonkeyPatch, container: FakeContainer) -> FakeSession:
    _azure(monkeypatch)
    ds.set_container(container)
    monkeypatch.setenv("ENVIRONMENT", "local")
    return _db(monkeypatch)


def test_the_route_keeps_the_file_under_tenant_and_case(
    monkeypatch: pytest.MonkeyPatch, mock_jwt_headers: dict[str, str]
) -> None:
    container = FakeContainer()
    _route_env(monkeypatch, container)
    with TestClient(app) as client:
        response = _post(client, mock_jwt_headers, customer_id=CUSTOMER, case_id=CASE)
    assert response.status_code == 200, response.text
    assert container.uploads[0]["name"].startswith(f"{TENANT}/{CASE}/")
    assert container.uploads[0]["name"].endswith("/Patel_DEA.pdf")
    (record,) = documents_module._UPLOAD_STORE.values()
    assert record.blob_path == container.uploads[0]["name"]


def test_the_route_needs_a_case_when_storage_is_on(
    monkeypatch: pytest.MonkeyPatch, mock_jwt_headers: dict[str, str]
) -> None:
    container = FakeContainer()
    _route_env(monkeypatch, container)
    with TestClient(app) as client:
        response = _post(client, mock_jwt_headers, customer_id=CUSTOMER, document_type="w_9")
    assert response.status_code == 422
    assert not container.uploads


def test_an_upload_with_no_type_and_no_case_is_accepted_but_not_stored(
    monkeypatch: pytest.MonkeyPatch, mock_jwt_headers: dict[str, str]
) -> None:
    """The current web page sends neither: it keeps working, with a database and storage on."""
    from app import settings_store

    container = FakeContainer()
    session = _route_env(monkeypatch, container)
    monkeypatch.setattr(settings_store, "is_db_enabled", lambda: True)
    with TestClient(app) as client:
        response = _post(client, mock_jwt_headers, customer_id=CUSTOMER)
    assert response.status_code == 200, response.text
    assert not container.uploads
    assert not session.asked


def test_a_case_without_a_document_type_is_422_with_a_database(
    monkeypatch: pytest.MonkeyPatch, mock_jwt_headers: dict[str, str]
) -> None:
    from app import settings_store

    container = FakeContainer()
    _route_env(monkeypatch, container)
    monkeypatch.setattr(settings_store, "is_db_enabled", lambda: True)
    with TestClient(app) as client:
        response = _post(client, mock_jwt_headers, customer_id=CUSTOMER, case_id=CASE)
    assert response.status_code == 422
    assert not container.uploads


def test_another_tenants_case_is_404_and_nothing_is_stored(
    monkeypatch: pytest.MonkeyPatch, mock_jwt_headers: dict[str, str]
) -> None:
    container = FakeContainer()
    _azure(monkeypatch)
    ds.set_container(container)
    _db(monkeypatch, case=False)
    with TestClient(app) as client:
        response = _post(client, mock_jwt_headers, customer_id=CUSTOMER, case_id=CASE)
    assert response.status_code == 404
    assert not container.uploads
    assert not documents_module._UPLOAD_STORE


def test_a_failed_store_means_the_upload_is_not_accepted(
    monkeypatch: pytest.MonkeyPatch, mock_jwt_headers: dict[str, str]
) -> None:
    container = FakeContainer(error=ServiceRequestError("down"))
    _route_env(monkeypatch, container)
    with TestClient(app) as client:
        response = _post(client, mock_jwt_headers, customer_id=CUSTOMER, case_id=CASE)
    assert response.status_code == 503
    assert not documents_module._UPLOAD_STORE


# ── the record of an upload (runtime.onboarding_case_document) ───────────────────────────────────


class RecordSession:
    """Takes the two statements of ``record_document``; fails on the insert when told to."""

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.statements: list[tuple[str, dict[str, Any]]] = []

    async def __aenter__(self) -> RecordSession:
        return self

    async def __aexit__(self, *exc: object) -> None:
        return None

    def begin(self) -> RecordSession:
        return self

    async def execute(self, statement: Any, params: dict[str, Any]) -> Any:
        sql = str(statement)
        self.statements.append((sql, params))
        if self.fail and "INSERT" in sql:
            from sqlalchemy.exc import SQLAlchemyError

            raise SQLAlchemyError("insert failed")

        class Result:
            def one(self) -> tuple[str, int]:
                return ("11111111-1111-1111-1111-111111111111", 2)

        return Result()


def _record_kwargs() -> dict[str, Any]:
    return {
        "document_type": "w_9",
        "document_type_uid": uuid.UUID("22222222-2222-2222-2222-222222222222"),
        "version_uid": uuid.UUID("33333333-3333-3333-3333-333333333333"),
        "blob": f"{TENANT}/{CASE}/doc/a.pdf",
        "size_bytes": 12,
        "content_type": "application/pdf",
        "sha256": b"\x01" * 32,
        "uploaded_by": "user-123",
        "created_by": None,
    }


@pytest.mark.anyio
async def test_the_upload_is_recorded_with_the_rule_version_and_the_blob_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    session = RecordSession()
    monkeypatch.setattr(ds, "get_sessionmaker", lambda: lambda: session)
    version = await ds.record_document(ds.UploadTarget(TENANT, CASE), **_record_kwargs())
    assert version == 2
    lock, retire, insert = session.statements
    assert "pg_advisory_xact_lock" in lock[0]  # two uploads of one document cannot share a version
    assert lock[1] == {"case_id": CASE, "key": "w_9"}
    assert "is_current = false" in retire[0]  # the earlier version stops being current
    assert "INSERT INTO runtime.onboarding_case_document" in insert[0]
    assert insert[1]["file_ref"] == f"{TENANT}/{CASE}/doc/a.pdf"
    assert insert[1]["key"] == "w_9"
    assert insert[1]["version_uid"] == "33333333-3333-3333-3333-333333333333"
    assert insert[1]["sha256"] == b"\x01" * 32
    assert str(ds.SYSTEM_USER_UID) == insert[1]["by"]  # no signed-in user id: the system user


@pytest.mark.anyio
async def test_when_the_record_cannot_be_written_the_blob_is_removed_and_it_is_a_503(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    container = FakeContainer()
    _azure(monkeypatch)
    ds.set_container(container)
    monkeypatch.setattr(ds, "get_sessionmaker", lambda: lambda: RecordSession(fail=True))
    with pytest.raises(HTTPException) as caught:
        await ds.record_document(ds.UploadTarget(TENANT, CASE), **_record_kwargs())
    assert caught.value.status_code == 503
    assert container.deleted == [f"{TENANT}/{CASE}/doc/a.pdf"]


@pytest.mark.anyio
async def test_when_the_client_goes_away_before_the_record_is_saved_the_blob_is_removed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A cancelled request (the client disconnected) must not leave a file with no record."""
    import asyncio

    class CancelledSession(RecordSession):
        async def execute(self, statement: Any, params: dict[str, Any]) -> Any:
            if "INSERT" in str(statement):
                raise asyncio.CancelledError
            return await super().execute(statement, params)

    container = FakeContainer()
    _azure(monkeypatch)
    ds.set_container(container)
    monkeypatch.setattr(ds, "get_sessionmaker", lambda: lambda: CancelledSession())
    with pytest.raises(asyncio.CancelledError):
        await ds.record_document(ds.UploadTarget(TENANT, CASE), **_record_kwargs())
    assert container.deleted == [f"{TENANT}/{CASE}/doc/a.pdf"]


def test_the_route_records_the_upload_with_its_sha256(
    monkeypatch: pytest.MonkeyPatch, mock_jwt_headers: dict[str, str]
) -> None:
    import hashlib

    from app.settings_store import UploadRule
    from mckesson_db.portal_settings import DocumentRule, rule_regex

    container = FakeContainer()
    _route_env(monkeypatch, container)
    rule = DocumentRule("w_9", "W-9", 1, 1_000_000, rule_regex(["application/pdf"]))
    type_uid, version_uid = uuid.uuid4(), uuid.uuid4()

    async def fake_rule(document_type: str | None) -> UploadRule:
        return UploadRule(rule=rule, document_type_uid=type_uid, version_uid=version_uid)

    recorded: list[dict[str, Any]] = []

    async def fake_record(target: Any, **kwargs: Any) -> int:
        recorded.append(kwargs)
        return 1

    monkeypatch.setattr(documents_module, "upload_rule_for", fake_rule)
    monkeypatch.setattr(documents_module, "record_document", fake_record)
    with TestClient(app) as client:
        response = _post(
            client,
            mock_jwt_headers,
            customer_id=CUSTOMER,
            case_id=CASE,
            document_type="w_9",
        )
    assert response.status_code == 200, response.text
    assert len(recorded) == 1
    body = container.uploads[0]["body"]
    assert recorded[0]["sha256"] == hashlib.sha256(body).digest()
    assert recorded[0]["document_type"] == "w_9"
    assert recorded[0]["document_type_uid"] == type_uid
    assert recorded[0]["version_uid"] == version_uid
    assert recorded[0]["blob"] == container.uploads[0]["name"]
