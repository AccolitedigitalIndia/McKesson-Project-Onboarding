from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from ..service import get_catalog

router = APIRouter(tags=["catalog"])


@router.get(
    "/catalog",
    summary="Data catalog: every fact a rule can use and every outcome it can produce",
)
def read_catalog() -> dict[str, Any]:
    return get_catalog().to_dict()
