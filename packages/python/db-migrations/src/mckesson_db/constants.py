"""Values shared by the models, the tests and the services that use the database."""

from __future__ import annotations

import uuid
from enum import StrEnum

SCHEMA = "onboard"

# The reserved internal tenant (McKesson). Migration 0003 seeds it with this uid and the
# database refuses to delete, renumber or disable it, or to create a second internal tenant.
# The migration holds its own copy of this literal on purpose: migrations are frozen
# snapshots and never import application code.
INTERNAL_TENANT_UID = uuid.UUID("00000000-0000-0000-0000-000000000001")


class TenantType(StrEnum):
    INTERNAL = "internal"
    EXTERNAL = "external"


class TenantStatus(StrEnum):
    ACTIVE = "active"
    DISABLED = "disabled"


class UserType(StrEnum):
    INTERNAL = "internal"
    EXTERNAL = "external"


class UserStatus(StrEnum):
    ACTIVE = "active"
    DISABLED = "disabled"


class SyncState(StrEnum):
    """Where an external user's Okta account stands relative to the portal's record."""

    PENDING = "pending"
    SYNCED = "synced"
    FAILED = "failed"
