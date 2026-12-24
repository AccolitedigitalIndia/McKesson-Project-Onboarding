"""`POST /scan`: the request body is the file; the answer is `clean` or `infected`.

The caller streams the raw bytes (`Content-Type: application/octet-stream`). The file is passed
chunk by chunk to clamd and never held in memory or written to disk here.

* 200 `{"status": "clean"}` or `{"status": "infected", "signature": "..."}`
* 413 the file is bigger than `MAX_SCAN_BYTES` (or clamd's own limit)
* 503 clamd cannot be reached or gave no clear answer. The caller must treat this as "not
  scanned" and refuse the file (fail closed).

Logs carry sizes, durations and the verdict, never a file name or content (ADR-0005).
"""

from __future__ import annotations

import time
from typing import Literal

from authz_core import trusted_service
from fastapi import APIRouter, HTTPException, Request
from mckesson_logging import Category, Outcome, get_logger
from pydantic import BaseModel

from app.clamd import ClamdClient, ScannerUnavailable, ScanTooLarge

router = APIRouter(tags=["scan"])
log = get_logger(__name__)


class ScanResponse(BaseModel):
    status: Literal["clean", "infected"]
    signature: str | None = None
    size_bytes: int


@router.post(
    "/scan",
    response_model=ScanResponse,
    responses={
        413: {"description": "File too large to scan"},
        503: {"description": "Scanner unavailable: treat the file as not scanned"},
    },
)
@trusted_service
async def scan(request: Request) -> ScanResponse:
    clamd: ClamdClient = request.app.state.clamd
    max_bytes: int = request.app.state.settings.max_scan_bytes

    declared = request.headers.get("content-length")
    if declared is not None and declared.isdigit() and int(declared) > max_bytes:
        log.warning(
            "scan_rejected",
            category=Category.INTEGRATION,
            outcome=Outcome.REJECTED,
            reason="too_large",
            size_bytes=int(declared),
        )
        raise HTTPException(status_code=413, detail="File too large to scan")

    started = time.monotonic()
    try:
        verdict, size = await clamd.scan(request.stream(), max_bytes)
    except ScanTooLarge as exc:
        log.warning(
            "scan_rejected",
            category=Category.INTEGRATION,
            outcome=Outcome.REJECTED,
            reason="too_large",
        )
        raise HTTPException(status_code=413, detail="File too large to scan") from exc
    except ScannerUnavailable as exc:
        log.error(
            "scan_failed",
            category=Category.INTEGRATION,
            outcome=Outcome.FAILURE,
            target_system="clamav",
            error_type=type(exc).__name__,
            reason=str(exc)[:80],
            duration_ms=round((time.monotonic() - started) * 1000),
        )
        raise HTTPException(status_code=503, detail="Scanner unavailable") from exc

    log.info(
        "file_scanned",
        category=Category.INTEGRATION,
        outcome=Outcome.SUCCESS,
        target_system="clamav",
        verdict="infected" if verdict.infected else "clean",
        signature=verdict.signature,
        size_bytes=size,
        duration_ms=round((time.monotonic() - started) * 1000),
    )
    return ScanResponse(
        status="infected" if verdict.infected else "clean",
        signature=verdict.signature,
        size_bytes=size,
    )
