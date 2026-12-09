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
    # The customer tenant the person belongs to, by uid (`tenant_uid`) OR by `tenant_code`: exactly
    # one is required. A request with neither is rejected (422) before anything is recorded or
    # sent. The tenant must be an existing external (customer) tenant.
    tenant_uid: uuid.UUID | None = None
    tenant_code: TenantCode | None = None
    # Stored as user_addon_info.is_primary.
    is_primary: bool = False
    # Okta's default user schema requires first/last name. The invitation is
    # generic, so they are optional and default from the email (see the route).
    first_name: str | None = Field(default=None, min_length=1, max_length=100)
    last_name: str | None = Field(default=None, min_length=1, max_length=100)

    @model_validator(mode="after")
    def _one_tenant(self) -> Self:
        if self.tenant_uid is None and self.tenant_code is None:
            raise ValueError("tenant_uid or tenant_code is required")
        if self.tenant_uid is not None and self.tenant_code is not None:
            raise ValueError("send tenant_uid or tenant_code, not both")
        return self


class InvitationResend(BaseModel):
    """Body of POST /invitationService/resend: the pending person's address."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr


class InvitationResult(BaseModel):
    """The answer to POST /invitationService: one outcome for every address.

    It says nothing about the person (not whether they exist, their uid, status or tenants), so a
    caller cannot use it to look people up. The calling service alone is told whether the address
    already had an account, in the `X-Address-Had-Account` header; it must not pass that on.
    """

    status: Literal["accepted"] = "accepted"


class InvitationRead(BaseModel):
    """The `onboard.user` row the invitation created. `status` is `invited` until sign-up."""

    model_config = ConfigDict(from_attributes=True)

    uid: uuid.UUID
    email: str
    tenant_uids: list[uuid.UUID]
    status: Literal["invited", "active", "disabled"]
    created_at: datetime


class RecoveryStateRequest(BaseModel):
    """Body of POST /invitationService/recovery-state: the address that asked for a reset."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr


class RecoveryState(BaseModel):
    """What Okta says about the account: used to finish a password reset safely."""

    status: str
    password_changed: datetime | None
    sub: str
