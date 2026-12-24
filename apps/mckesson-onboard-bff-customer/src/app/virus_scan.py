"""Virus scan of an uploaded file, before it is accepted (MK2-03-02 AC3).

The customer API does not run ClamAV itself. It streams the file to the scan-service
(`services/mckesson-onboard-scan-service`), which passes it to ClamAV and answers `clean` or
`infected`. This module is that call and what the upload does with the answer.

Two backends, chosen by ``SCAN_BACKEND``:

* ``clamav``: the real scan. Default outside ``ENVIRONMENT=local``.
* ``fake``: accepts every file, does nothing. Default in local development only; the app refuses
  to start with it anywhere else (`app.boot_checks.assert_scanner_configured`).

Fail closed: if the scan-service cannot be reached, times out, refuses our key or gives an answer we
do not understand, the upload is refused with 503 (the user may try again). A file that was not
scanned is never accepted. An infected file is refused with 422 and the code ``file_infected``.

Nothing here logs a file name or any content (ADR-0005): the log has sizes, durations, the verdict
and the signature name.
"""

from __future__ import annotations

import os
import time
from collections.abc import AsyncIterator
from dataclasses import dataclass

import httpx
from app.auth import is_development_env
from app.logging import get_logger
from fastapi import HTTPException, UploadFile
from mckesson_logging import Category, Outcome

log = get_logger(__name__)

_CHUNK = 64 * 1024
_DEFAULT_TIMEOUT_SECONDS = 30.0
API_KEY_HEADER = "X-API-Key"


@dataclass(frozen=True)
class ScanSettings:
    backend: str
    url: str
    api_key: str
    timeout_seconds: float


def scan_settings() -> ScanSettings:
    """Read the settings at each call, so a test (or a restart) sees the current environment."""
    backend = os.getenv("SCAN_BACKEND", "").strip().lower()
    if not backend:
        backend = "fake" if is_development_env() else "clamav"
    raw_timeout = os.getenv("SCAN_TIMEOUT_SECONDS", "").strip()
    try:
        timeout = float(raw_timeout) if raw_timeout else _DEFAULT_TIMEOUT_SECONDS
    except ValueError:
        timeout = _DEFAULT_TIMEOUT_SECONDS
    return ScanSettings(
        backend=backend,
        url=os.getenv("SCAN_SERVICE_URL", "").strip().rstrip("/"),
        api_key=os.getenv("SCAN_SERVICE_API_KEY", "").strip(),
        timeout_seconds=timeout if timeout > 0 else _DEFAULT_TIMEOUT_SECONDS,
    )


async def _chunks(file: UploadFile) -> AsyncIterator[bytes]:
    """The file, one chunk at a time, from the start. Never the whole file in memory."""
    await file.seek(0)
    while True:
        chunk = await file.read(_CHUNK)
        if not chunk:
            break
        yield chunk
    await file.seek(0)


def _unavailable(reason: str, started: float, **fields: object) -> HTTPException:
    log.error(
        "file_scan_unavailable",
        category=Category.INTEGRATION,
        outcome=Outcome.FAILURE,
        target_system="scan-service",
        reason=reason,
        duration_ms=round((time.monotonic() - started) * 1000),
        **fields,
    )
    return HTTPException(
        status_code=503, detail="File scanning is unavailable right now. Please try again."
    )


def skip_unstored_upload() -> bool:
    """True when a file that will NOT be kept may go unscanned: a deployed environment whose
    scanner is not set up yet. Nothing is stored, so nothing unscanned can reach anyone."""
    settings = scan_settings()
    configured = bool(settings.url and settings.api_key)
    return settings.backend == "clamav" and not configured and not is_development_env()


async def scan_upload(
    file: UploadFile,
    size_bytes: int,
    transport: httpx.AsyncBaseTransport | None = None,
) -> bool:
    """Scan `file`; raise `HTTPException` when it must be refused.

    Returns True when ClamAV found it clean and False when the local ``fake`` backend skipped it.

    `transport` is for tests only.
    """
    settings = scan_settings()
    if settings.backend == "fake":
        log.info(
            "file_scan_skipped",
            category=Category.INTEGRATION,
            outcome=Outcome.SKIPPED,
            backend="fake",
            size_bytes=size_bytes,
        )
        return False
    if settings.backend != "clamav" or not settings.url:
        # A setting that cannot be used is the same as a scanner that is down: refuse the file.
        raise _unavailable("not_configured", time.monotonic(), backend=settings.backend)

    started = time.monotonic()
    headers = {"Content-Type": "application/octet-stream"}
    if settings.api_key:
        headers[API_KEY_HEADER] = settings.api_key
    try:
        async with httpx.AsyncClient(timeout=settings.timeout_seconds, transport=transport) as c:
            response = await c.post(f"{settings.url}/scan", content=_chunks(file), headers=headers)
    except httpx.HTTPError as exc:
        raise _unavailable("unreachable", started, error_type=type(exc).__name__) from exc

    duration_ms = round((time.monotonic() - started) * 1000)
    if response.status_code == 413:
        log.warning(
            "file_scan_rejected",
            category=Category.INTEGRATION,
            outcome=Outcome.REJECTED,
            target_system="scan-service",
            reason="too_large",
            size_bytes=size_bytes,
        )
        raise HTTPException(status_code=413, detail="File is too large to scan")
    if response.status_code != 200:
        # 401 (our key is wrong), 503 (ClamAV is down), anything else: not scanned.
        raise _unavailable("bad_status", started, status_code=response.status_code)
    try:
        body = response.json()
        verdict = body["status"]
    except (ValueError, KeyError, TypeError) as exc:
        raise _unavailable("bad_answer", started) from exc

    if verdict == "clean":
        log.info(
            "file_scanned",
            category=Category.INTEGRATION,
            outcome=Outcome.SUCCESS,
            target_system="scan-service",
            verdict="clean",
            size_bytes=size_bytes,
            duration_ms=duration_ms,
        )
        return True
    if verdict == "infected":
        log.warning(
            "file_scan_infected",
            category=Category.SECURITY,
            outcome=Outcome.REJECTED,
            target_system="scan-service",
            signature=str(body.get("signature") or "")[:80],
            size_bytes=size_bytes,
            duration_ms=duration_ms,
        )
        raise HTTPException(
            status_code=422,
            detail={
                "code": "file_infected",
                "message": "The file failed the virus scan and was not accepted.",
            },
        )
    raise _unavailable("unknown_verdict", started)
