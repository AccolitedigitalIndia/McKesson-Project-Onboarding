"""API schemas for POST /invitationService."""

from __future__ import annotations

import unicodedata
import uuid
from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    EmailStr,
    StringConstraints,
    model_validator,
)

TenantCode = Annotated[str, StringConstraints(pattern=r"^[A-Z][A-Z0-9_]{1,24}$")]

# Okta's default user profile allows at most 50 characters in firstName / lastName
# (MPL344-D2). A longer name is refused here, before anything is recorded or sent to Okta.
OKTA_NAME_MAX_LENGTH = 50

# Besides letters (any script, with their accents), a name may hold only these: enough for
# "O'Brien", "Mary-Jane", "St. John, Jr.". Anything else (<, >, digits, $, newlines, ...) is
# refused: Okta rejects markup in names, and a name has no use for the rest.
_NAME_PUNCTUATION = frozenset(" '’-.,")


def _okta_safe_name(value: str) -> str:
    for char in value:
        if char.isalpha() or unicodedata.category(char).startswith("M"):
            continue
        if char not in _NAME_PUNCTUATION:
            raise ValueError("contains characters that are not allowed")
    if not any(char.isalpha() for char in value):
        raise ValueError("must contain a letter")
    return value


PersonName = Annotated[
    str,
    StringConstraints(min_length=1, max_length=OKTA_NAME_MAX_LENGTH),
    AfterValidator(_okta_safe_name),
]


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
    # At most 50 characters, letters and a little punctuation (PersonName).
    first_name: PersonName | None = None
    last_name: PersonName | None = None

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
    # Used only when the Okta user has to be made again (a resume): the person's name, as for the
    # first invitation. Left out: the same placeholders (``Test User``) as there.
    first_name: PersonName | None = None
    last_name: PersonName | None = None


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


# An Okta user id (00u...): letters and digits only, so it is safe in Okta's URL path.
OktaUserId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9]{1,64}$")]


class RecoveryStateRequest(BaseModel):
    """Body of POST /invitationService/recovery-state: the account, by `email` (the address that
    asked for a reset) OR by `okta_user_id` (bff-customer's Okta event hook, MPL344-D1).
    Exactly one is required."""

    model_config = ConfigDict(extra="forbid")

    email: EmailStr | None = None
    okta_user_id: OktaUserId | None = None

    @model_validator(mode="after")
    def _one_key(self) -> Self:
        if (self.email is None) == (self.okta_user_id is None):
            raise ValueError("send email or okta_user_id, exactly one")
        return self

    @property
    def login(self) -> str:
        """What Okta's GET /api/v1/users/{login} takes: the id or the login (email)."""
        return str(self.okta_user_id if self.okta_user_id is not None else self.email)


class FactorResetRequest(BaseModel):
    """Body of POST /invitationService/reset-factors: the Okta account whose factors go."""

    model_config = ConfigDict(extra="forbid")

    okta_user_id: OktaUserId


class RecoveryState(BaseModel):
    """What Okta says about the account: used to finish a password reset safely."""

    status: str
    password_changed: datetime | None
    sub: str
