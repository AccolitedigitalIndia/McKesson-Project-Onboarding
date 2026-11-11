"""The fact catalog API.

Contract for the rule editor (onboard-rules / onboard-mcp) and the decision
service: **read-only**. There are deliberately no PUT / PATCH / DELETE routes,
and the only write is the admin `POST /facts`. The decision service reads this
and caches it.

No authentication: services under `services/` are internal-only and reached on
a private network (see services/README.md). That means "only an admin can add
facts" is enforced upstream (the BFF / MCP), NOT in this service. Add a
service-to-service auth dependency (at least on `POST`) before exposing it wider.
"""

from __future__ import annotations

from itertools import groupby
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status

from app.db.models import Fact
from app.db.session import SessionDep
from app.repositories.facts import DuplicateFactError, FactRepository
from app.schemas.fact import (
    CategoryGroup,
    FactCreate,
    FactDetail,
    FactKind,
    FactList,
    FactRead,
    FactsByCategory,
    RelatedFactRead,
)

router = APIRouter(prefix="/facts", tags=["facts"])


@router.get("", response_model=FactList)
async def list_facts(
    session: SessionDep,
    kind: Annotated[
        FactKind | None,
        Query(description="fact, outcome or both; `fact` and `outcome` also match `both` entries"),
    ] = None,
    category: Annotated[str | None, Query(max_length=50)] = None,
) -> FactList:
    facts = await FactRepository(session).list_facts(kind=kind, category=category)
    return FactList(facts=[FactRead.model_validate(f) for f in facts], count=len(facts))


# Declared before "/{name}" so "by-category" is not captured as a fact name.
@router.get("/by-category", response_model=FactsByCategory)
async def facts_by_category(session: SessionDep) -> FactsByCategory:
    facts = await FactRepository(session).list_facts()  # already ordered by category, name
    groups = [
        CategoryGroup(category=category, facts=[FactRead.model_validate(f) for f in members])
        for category, members in groupby(facts, key=lambda f: f.category)
    ]
    return FactsByCategory(categories=groups)


@router.get("/{name}", response_model=FactDetail)
async def get_fact(name: str, session: SessionDep) -> FactDetail:
    fact = await FactRepository(session).get_by_name(name)
    if fact is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="fact not found")
    return _detail(fact)


@router.post("", response_model=FactRead, status_code=status.HTTP_201_CREATED)
async def create_fact(body: FactCreate, session: SessionDep) -> Fact:
    """Admin-only (enforced upstream, see module docstring). Never overwrites an existing fact."""
    try:
        fact = await FactRepository(session).create(body)
    except DuplicateFactError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    await session.commit()
    return fact


def _detail(fact: Fact) -> FactDetail:
    return FactDetail(
        **FactRead.model_validate(fact).model_dump(),
        related=[
            RelatedFactRead.model_validate(
                {"name": link.related_fact.name, "relationship_type": link.relationship_type}
            )
            for link in fact.relationships
        ],
    )
