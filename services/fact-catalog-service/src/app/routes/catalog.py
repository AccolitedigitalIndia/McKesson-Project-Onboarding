"""`GET /catalog`: the catalog in the shape its consumers already expect.

The MCP tool `get_fact_catalog` calls `GET /catalog` and reads `facts` and
`outcomes` (filtering by kind and searching name / label / aliases / description
itself); until this service existed, onboard-rules served that endpoint. The rule
editor's validators (`FactCatalog` in onboard-rules `validators/context.py`) need
`has_fact`, `has_outcome`, `label`, `collected` and `check_value`; this response carries
everything they derive those from (`label`, `collected_at_intake`, `type`, `allowed_values`).

Read-only, like everything the editor and the decision service call.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.db.models import FactKind
from app.db.session import SessionDep
from app.repositories.facts import FactRepository
from app.schemas.fact import CatalogRead, FactRead

router = APIRouter(prefix="/catalog", tags=["catalog"])


@router.get("", response_model=CatalogRead)
async def get_catalog(session: SessionDep) -> CatalogRead:
    repo = FactRepository(session)
    # An entry of kind "both" is listed under both, so each list is complete for its use:
    # `facts` is what a rule may read, `outcomes` is what a rule may set.
    facts = await repo.list_facts(kind=FactKind.FACT)
    outcomes = await repo.list_facts(kind=FactKind.OUTCOME)
    return CatalogRead(
        facts=[FactRead.model_validate(f) for f in facts],
        outcomes=[FactRead.model_validate(o) for o in outcomes],
    )
