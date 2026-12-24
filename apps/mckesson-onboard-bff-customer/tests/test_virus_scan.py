"""The upload virus scan (MK2-03-02 AC3): what the API does with the scan-service answer."""

from __future__ import annotations

import io

import httpx
import pytest
from app.boot_checks import assert_scanner_configured
from app.virus_scan import scan_settings, scan_upload
from fastapi import HTTPException, UploadFile

URL = "http://scan.test"


@pytest.fixture(autouse=True)
def _clamav(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SCAN_BACKEND", "clamav")
    monkeypatch.setenv("SCAN_SERVICE_URL", URL)
    monkeypatch.setenv("SCAN_SERVICE_API_KEY", "scan-key")


def _file(data: bytes = b"%PDF-1.4 hello") -> UploadFile:
    return UploadFile(file=io.BytesIO(data), filename="a.pdf")


def _transport(
    status: int = 200, json: object | None = None, seen: list[httpx.Request] | None = None
) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        return httpx.Response(status, json=json)

    return httpx.MockTransport(handler)


async def test_clean_file_passes_and_sends_the_key_and_the_bytes() -> None:
    seen: list[httpx.Request] = []
    transport = _transport(json={"status": "clean", "size_bytes": 14}, seen=seen)
    await scan_upload(_file(), 14, transport=transport)
    assert seen[0].url == f"{URL}/scan"
    assert seen[0].headers["x-api-key"] == "scan-key"
    assert seen[0].content == b"%PDF-1.4 hello"


async def test_infected_file_is_refused_with_422() -> None:
    transport = _transport(json={"status": "infected", "signature": "Eicar-Test-Signature"})
    with pytest.raises(HTTPException) as caught:
        await scan_upload(_file(), 14, transport=transport)
    assert caught.value.status_code == 422
    assert caught.value.detail["code"] == "file_infected"  # type: ignore[index]
    assert "Eicar" not in str(caught.value.detail)  # the signature name is for the log only


@pytest.mark.parametrize("status", [401, 500, 502, 503])
async def test_a_scanner_that_cannot_answer_fails_closed(status: int) -> None:
    with pytest.raises(HTTPException) as caught:
        await scan_upload(_file(), 14, transport=_transport(status, json={"detail": "x"}))
    assert caught.value.status_code == 503


async def test_unreachable_scanner_fails_closed() -> None:
    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(HTTPException) as caught:
        await scan_upload(_file(), 14, transport=httpx.MockTransport(boom))
    assert caught.value.status_code == 503


@pytest.mark.parametrize("body", [{"status": "maybe"}, {"nothing": 1}, ["x"]])
async def test_an_answer_we_do_not_understand_fails_closed(body: object) -> None:
    with pytest.raises(HTTPException) as caught:
        await scan_upload(_file(), 14, transport=_transport(json=body))
    assert caught.value.status_code == 503


async def test_a_file_too_large_to_scan_is_413() -> None:
    with pytest.raises(HTTPException) as caught:
        await scan_upload(_file(), 14, transport=_transport(413, json={"detail": "x"}))
    assert caught.value.status_code == 413


async def test_missing_url_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SCAN_SERVICE_URL")
    with pytest.raises(HTTPException) as caught:
        await scan_upload(_file(), 14)
    assert caught.value.status_code == 503


async def test_fake_backend_accepts_without_calling_anything(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SCAN_BACKEND", "fake")
    await scan_upload(_file(), 14, transport=_transport(500))  # would fail if it were called


def test_default_backend_is_fake_locally_and_clamav_elsewhere(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("SCAN_BACKEND")
    monkeypatch.setenv("ENVIRONMENT", "local")
    assert scan_settings().backend == "fake"
    monkeypatch.setenv("ENVIRONMENT", "dev")
    assert scan_settings().backend == "clamav"


def test_boot_check_needs_the_real_scanner_outside_local(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "production")
    assert_scanner_configured()  # the autouse settings are complete

    monkeypatch.setenv("SCAN_BACKEND", "fake")
    with pytest.raises(RuntimeError, match="SCAN_BACKEND"):
        assert_scanner_configured()
    monkeypatch.setenv("SCAN_BACKEND", "clamav")
    # A missing scanner does not stop the app; the upload route refuses what it would store.
    for name in ("SCAN_SERVICE_URL", "SCAN_SERVICE_API_KEY"):
        monkeypatch.delenv(name)
        assert_scanner_configured()
        monkeypatch.setenv(name, "x")


def test_boot_check_is_off_locally(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "local")
    monkeypatch.setenv("SCAN_BACKEND", "fake")
    assert_scanner_configured()
