"""Request/response models for the sample `items` resource.

These are the service's own HTTP contract. A BFF that calls this service owns
its own browser-facing contract in `lasso-schemas` / `@lasso/api-types`.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

# One enum drives both the API contract and the database CHECK constraint.
from app.db.models import ItemStatus

__all__ = ["ItemCreate", "ItemPage", "ItemRead", "ItemStatus", "ItemUpdate"]

Name = Annotated[str, Field(min_length=1, max_length=200)]
Description = Annotated[str, Field(max_length=2000)]


class ItemCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: Name
    description: Description | None = None


class ItemUpdate(BaseModel):
    """Partial update: only fields present in the request body are changed."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: Name | None = None
    description: Description | None = None
    status: ItemStatus | None = None

    @model_validator(mode="after")
    def _reject_null_for_required_columns(self) -> ItemUpdate:
        # `description` may be cleared with null; `name` and `status` are NOT NULL.
        for field in ("name", "status"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class ItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    description: str | None
    status: ItemStatus
    created_at: datetime
    updated_at: datetime


class ItemPage(BaseModel):
    items: list[ItemRead]
    limit: int
    offset: int
