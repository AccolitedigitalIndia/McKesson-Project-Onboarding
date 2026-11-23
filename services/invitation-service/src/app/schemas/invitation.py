"""API schemas for POST /invitationService."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class InvitationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    # Okta's default user schema requires first/last name. The invitation is
    # generic, so they are optional and default from the email (see the route).
    # The customer tenant the person belongs to. Omit it to park them on the placeholder
    # `UNASSIGNED` tenant (DEFAULT_TENANT_UID); it must be an existing, active external tenant.
    tenant_id: uuid.UUID | None = None
    first_name: str | None = Field(default=None, min_length=1, max_length=100)
    last_name: str | None = Field(default=None, min_length=1, max_length=100)


class InvitationRead(BaseModel):
    """The `onboard.user` row the invitation created. `status` is `invited` until sign-up."""

    model_config = ConfigDict(from_attributes=True)

    uid: uuid.UUID
    email: str
    tenant_ids: list[uuid.UUID] = Field(validation_alias="tenant_uids")
    status: Literal["invited", "active", "disabled"]
    created_at: datetime
