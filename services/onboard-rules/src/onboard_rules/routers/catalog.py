from __future__ import annotations

from typing import Annotated, Any

from authz_core import trusted_service_for
from fastapi import APIRouter, Depends

from ..callers import CALLERS
from ..deps import Actor, needs_any
from ..permissions import VIEW
from ..service import get_catalog

router = APIRouter(tags=["catalog"])


@router.get(
    "/catalog",
    summary="Data catalog: every fact a rule can use and every outcome it can produce",
)
@trusted_service_for(*CALLERS)
def read_catalog(_: Annotated[Actor, Depends(needs_any(*VIEW))]) -> dict[str, Any]:
    return get_catalog().to_dict()
