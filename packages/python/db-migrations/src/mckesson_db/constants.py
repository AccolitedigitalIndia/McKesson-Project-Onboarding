"""Values shared by the models, the tests and the services that use the database."""

from __future__ import annotations

import uuid
from enum import StrEnum

SCHEMA = "onboard"

# The reserved internal tenants follow one pattern so branches never pick the same uid: the last
# group reads 10000 (McKesson), 20000 (Provider Solutions), 30000 (SES). A new reserved tenant takes
# the next step (40000, ...). Random uids (gen_random_uuid) can never equal one of these.
#
# McKesson is the super tenant: a member of it sees the data of every tenant (what a member may DO
# still comes from their roles). Migration 0003 seeded it as ...000001; migration MTIS_0001 moves it
# to this uid. The database refuses to delete, renumber or disable it. The migrations hold their own
# copy of these literals on purpose: migrations are frozen snapshots and never import app code.
# New code: use SUPER_TENANT_UID where the meaning is "sees every tenant"; INTERNAL_TENANT_UID is
# the same value under its older name (the McKesson tenant).
INTERNAL_TENANT_UID = uuid.UUID("00000000-0000-0000-0000-000000010000")
SUPER_TENANT_UID = INTERNAL_TENANT_UID

# Placeholder external tenant (migration 0004). Invited users are parked here until they are
# assigned to their real customer tenant. Like the internal uid, the migration keeps its own copy.
UNASSIGNED_TENANT_UID = uuid.UUID("00000000-0000-0000-0000-000000000002")


# Internal tenants (migration MTIS_0001). More than one internal tenant is allowed; these two are
# reserved: the database refuses to delete, renumber or disable them. Provider Solutions owns the
# cases of phase 1 and holds the staff who used to sit in the McKesson tenant. SES is reserved for
# later and has no members yet. TODO: phase 1 assumes Provider Solutions is the only group that
# owns cases and the default home of new staff; make that configurable when more groups exist.
# Like the uids above, the migration keeps its own copy.
PROVIDER_SOLUTIONS_TENANT_UID = uuid.UUID("00000000-0000-0000-0000-000000020000")
PROVIDER_SOLUTIONS_TENANT_CODE = "PS"
SES_TENANT_UID = uuid.UUID("00000000-0000-0000-0000-000000030000")
SES_TENANT_CODE = "SES"

# Every reserved internal tenant: refused deletion, renumbering and disabling by the database.
RESERVED_INTERNAL_TENANT_UIDS = (
    INTERNAL_TENANT_UID,
    PROVIDER_SOLUTIONS_TENANT_UID,
    SES_TENANT_UID,
)


# The system user (migration 0003, seeded right after the internal tenant): who work the system does
# itself is recorded against, for example by the workflow engine. Its uid is the maximum UUID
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


class RoleType(StrEnum):
    """Who may hold a role (``auth_group.role_type``, required).

    The external roles are the customer contacts (``primary`` and ``secondary``); every other role
    is internal.
    """

    INTERNAL = "internal"
    EXTERNAL = "external"


class UserStatus(StrEnum):
    # recorded from an onboarding request: not approved, not yet invited
    PENDING_APPROVAL = "pending_approval"
    INVITED = "invited"  # invitation email sent; the person has not created their account yet
    ACTIVE = "active"
    DISABLED = "disabled"


# The statuses an Okta lifecycle event can move a user from or to: the CHECKs on
# user_okta_status_event (migration OKTA_0001). A pending_approval user has no Okta account (no
# okta_user_id, which is how an event finds its user), so no event names that status.
OKTA_EVENT_USER_STATUSES = (UserStatus.INVITED, UserStatus.ACTIVE, UserStatus.DISABLED)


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
