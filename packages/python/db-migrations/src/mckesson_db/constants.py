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

# Placeholder external tenant (migration 0004). Invited users are parked here until they are
# assigned to their real customer tenant. Like the internal uid, the migration keeps its own copy.
UNASSIGNED_TENANT_UID = uuid.UUID("00000000-0000-0000-0000-000000000002")


# The system user (migration 0003, seeded right after the internal tenant): who work the system does
# itself is recorded against (background jobs, timers, integrations, the workflow engine), so a
# table that requires created_by and updated_by has a user to point at. Its uid is the maximum UUID
# (RFC 9562 "Max UUID"): gen_random_uuid() can never produce it. It is internal, disabled (it can
# never sign in and is never offered as an assignee) and a member of the internal tenant. Like the
# tenant uids above, the migration keeps its own copy of these values.
SYSTEM_USER_UID = uuid.UUID(int=(1 << 128) - 1)  # ffffffff-ffff-ffff-ffff-ffffffffffff
SYSTEM_USER_EMAIL = "workflow-engine@system.invalid"  # .invalid never resolves (RFC 2606)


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
    INVITED = "invited"  # invitation email sent; the person has not created their account yet
    ACTIVE = "active"
    DISABLED = "disabled"


class OktaStatusEventOutcome(StrEnum):
    """What one Okta lifecycle event did to the user (``user_okta_status_event.outcome``)."""

    APPLIED = "applied"  # the user's status or Okta details changed
    UNCHANGED = "unchanged"  # the newest event, but the user already was in that state
    SUPERSEDED = "superseded"  # older than an event already processed: kept, not applied


class SyncState(StrEnum):
    """Where an external user's Okta account stands relative to the portal's record."""

    PENDING = "pending"
    SYNCED = "synced"
    FAILED = "failed"
