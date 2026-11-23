"""API schemas for POST /invitationService."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints, model_validator

TenantCode = Annotated[str, StringConstraints(pattern=r"^[A-Z][A-Z0-9_]{1,24}$")]


class InvitationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    # The customer tenant the person belongs to, by uid (`tenant_id`) OR by `tenant_code`: exactly
    # one is required. A request with neither is rejected (422) before anything is recorded or
    # sent. The tenant must be an existing external (customer) tenant.
    tenant_id: uuid.UUID | None = None
    tenant_code: TenantCode | None = None
    # Stored as user_addon_info.is_primary.
    is_primary: bool = False
    # Okta's default user schema requires first/last name. The invitation is
    # generic, so they are optional and default from the email (see the route).
    first_name: str | None = Field(default=None, min_length=1, max_length=100)
    last_name: str | None = Field(default=None, min_length=1, max_length=100)

    @model_validator(mode="after")
    def _one_tenant(self) -> Self:
        if self.tenant_id is None and self.tenant_code is None:
            raise ValueError("tenant_id or tenant_code is required")
        if self.tenant_id is not None and self.tenant_code is not None:
            raise ValueError("send tenant_id or tenant_code, not both")
        return self


class InvitationRead(BaseModel):
    """The `onboard.user` row the invitation created. `status` is `invited` until sign-up."""

    model_config = ConfigDict(from_attributes=True)

    uid: uuid.UUID
    email: str
    tenant_ids: list[uuid.UUID] = Field(validation_alias="tenant_uids")
    status: Literal["invited", "active", "disabled"]
    created_at: datetime
