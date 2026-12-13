from __future__ import annotations

from typing import Annotated

from authz_core import public
from fastapi import APIRouter, Depends, Response
from mckesson_logging import get_logger
from sqlalchemy import text
from sqlalchemy.orm import Session

from .. import __version__
from ..db import get_session
from ..schemas import HealthOut

log = get_logger(__name__)
router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthOut, summary="Health check")
@public
def health(response: Response, session: Annotated[Session, Depends(get_session)]) -> HealthOut:
    try:
        session.execute(text("SELECT 1"))
        db = "ok"
    except Exception as exc:  # any failure means "degraded"; the reason is logged, not returned
        log.warning("health_check_failed", dependency="database", error=type(exc).__name__)
        db = "error"
        response.status_code = 503
    return HealthOut(status="ok" if db == "ok" else "degraded", version=__version__, database=db)
