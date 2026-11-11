"""Request/response models for the fact catalog (the service's own HTTP contract).

`FactDefinition` is also what `facts.yaml` is validated against, so the seed
file and `POST /facts` accept exactly the same shape. The enums are the ones
that generate the database CHECK constraints.

The entry shape matches what the rule editor's validators and the MCP tool
`get_fact_catalog` already consume: `name`, `label`, `aliases`, `type`,
`allowed_values`, `description`, and `collected_at_intake` /
`downstream_systems` for facts.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.db.models import (
    CHOICE_TYPES,
    FactKind,
    FactSource,
    FactType,
    RelationshipType,
)

__all__ = [
    "CatalogRead",
    "CategoryGroup",
    "FactCreate",
    "FactDefinition",
    "FactDetail",
    "FactKind",
    "FactList",
    "FactRead",
    "FactSource",
    "FactType",
    "FactsByCategory",
    "RelatedDefinition",
    "RelatedFactRead",
    "RelationshipType",
]

# The token rule files use in `uses:` / `produces:`.
Name = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$", max_length=100)]
Category = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*$", max_length=50)]
# The business name; example-table column headings are matched against it.
Label = Annotated[str, Field(min_length=1, max_length=100)]
Alias = Annotated[str, Field(min_length=1, max_length=100)]
Description = Annotated[str, Field(min_length=1, max_length=2000)]
Example = Annotated[str, Field(max_length=500)]
AllowedValue = Annotated[str, Field(min_length=1, max_length=100)]
Downstream = Annotated[str, Field(min_length=1, max_length=100)]


class _FactFields(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: Name
    label: Label
    aliases: list[Alias] = Field(default_factory=list)
    kind: FactKind
    type: FactType
    category: Category
    description: Description
    example: Example | None = None
    allowed_values: list[AllowedValue] | None = None
    collected_at_intake: bool = True
    downstream_systems: list[Downstream] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_allowed_values(self) -> Self:
        if self.type in CHOICE_TYPES and not self.allowed_values:
            raise ValueError(f"allowed_values is required (non-empty) for type {self.type.value!r}")
        if self.allowed_values is not None:
            if self.type not in CHOICE_TYPES:
                raise ValueError(
                    "allowed_values only applies to types choice and choices "
                    f"(got {self.type.value!r})"
                )
            if len(set(self.allowed_values)) != len(self.allowed_values):
                raise ValueError("allowed_values must not contain duplicates")
        return self

    @model_validator(mode="after")
    def _check_aliases_and_downstream(self) -> Self:
        folded = [a.lower() for a in self.aliases]
        if len(set(folded)) != len(folded):
            raise ValueError("aliases must not contain duplicates (ignoring case)")
        if self.label.lower() in folded:
            raise ValueError("an alias must differ from the label (ignoring case)")
        if len(set(self.downstream_systems)) != len(self.downstream_systems):
            raise ValueError("downstream_systems must not contain duplicates")
        return self


class FactCreate(_FactFields):
    """Body of `POST /facts`."""


class RelatedDefinition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name
    relationship_type: RelationshipType


class FactDefinition(_FactFields):
    """One entry of `facts.yaml`: a fact plus its outgoing links."""

    related: list[RelatedDefinition] = Field(default_factory=list)


class FactRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    label: str
    aliases: list[str]
    kind: FactKind
    type: FactType
    category: str
    description: str
    example: str | None
    allowed_values: list[str] | None
    collected_at_intake: bool
    downstream_systems: list[str]
    source: FactSource
    created_at: datetime
    updated_at: datetime


class RelatedFactRead(BaseModel):
    name: str
    relationship_type: RelationshipType


class FactDetail(FactRead):
    related: list[RelatedFactRead]


class FactList(BaseModel):
    facts: list[FactRead]
    count: int


class CategoryGroup(BaseModel):
    category: str
    facts: list[FactRead]


class FactsByCategory(BaseModel):
    categories: list[CategoryGroup]


class CatalogRead(BaseModel):
    """`GET /catalog`: the shape the rule editor and the MCP tool already expect.

    An entry with kind `both` appears in both lists, because it is an input
    to some rules and an output of others.
    """

    facts: list[FactRead]
    outcomes: list[FactRead]
