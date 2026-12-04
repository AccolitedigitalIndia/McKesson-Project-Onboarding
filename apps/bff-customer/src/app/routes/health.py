from typing import Any

from app.limiter import limiter
from authz_core import public
from fastapi import APIRouter

router = APIRouter()


_HEALTH_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {
        "content": {
            "application/json": {
                "example": {"status": "ok", "version": "0.1.0"},
            }
        }
    }
}


@router.get("/health", responses=_HEALTH_RESPONSES)
@public
@limiter.exempt  # type: ignore[untyped-decorator]
async def health() -> dict[str, str]:
    return {"status": "ok", "version": "0.1.0"}
