"""The seam between the Command Center and wherever onboarding cases live.

Routes and role rules only talk to `CaseSource`. Today the only implementation is
`MockCaseSource` (a JSON fixture, in memory); the case/workflow service and the Salesforce sync
will implement the same Protocol, so the dashboard does not change when real data arrives.

Who may do what (role, case state) is decided in `app.cases.rules` before a source is asked to
change anything; a source still refuses a change its own data does not allow.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from app.cases.records import CaseRecord, IncomingRecord, StaffRecord
from shared_api import StaffRole


class CaseNotFoundError(LookupError):
    """No case with this id (or not one the caller may see)."""


class StaffNotFoundError(LookupError):
    """The case system has no staff record for the signed-in user in this role."""


class CaseActionRefusedError(RuntimeError):
    """The case's current state does not allow this change. `reason` is a stable key."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class CaseSource(Protocol):
    name: str

    async def staff(self) -> Sequence[StaffRecord]: ...

    async def cases(self) -> Sequence[CaseRecord]: ...

    async def incoming(self) -> Sequence[IncomingRecord]: ...

    async def last_synced_at(self) -> datetime | None:
        """When case data was last refreshed from Salesforce (None: unknown)."""
        ...

    async def identify(self, *, role: StaffRole, email: str) -> StaffRecord:
        """The staff record for the signed-in user acting in `role`.

        Raises `StaffNotFoundError` when there is none."""
        ...

    # Tenancy (ADR-0008): every case, incoming practice and staff record carries the internal
    # tenant it belongs to (`tenant_uid`). A source returns all of them; the routes keep only
    # those the caller's tenants allow before any rule or action sees them.

    # The three actions below change a case. The route checks the caller and the case first, but
    # the case can change between that check and the call, so every implementation MUST re-check
    # its preconditions itself, atomically with the change (one lock, one transaction or one
    # conditional update), and raise `CaseActionRefusedError(reason)` when they no longer hold or
    # `CaseNotFoundError` when the case is gone. The route turns those into 409 and 404.

    async def assign_owner(self, case_id: str, owner_id: str, *, actor_id: str) -> CaseRecord:
        """Team Lead: set or change the owner.

        Preconditions: the case is live (open and in onboarding), else `not_live`; `owner_id`
        is an Onboarding Specialist in the tenant that owns the case, else `unknown_assignee`."""
        ...

    async def release(self, case_id: str, *, actor_id: str) -> CaseRecord:
        """Sales "Start onboarding": release a reviewed case to customer intake.

        Preconditions: the case is ready for review, else `not_ready_for_review`; it has no
        open release issue, else `release_issues_open`; `actor_id` is the case's sales rep,
        in the tenant that owns the case, else `not_your_case`."""
        ...

    async def pick_up_handoff(self, case_id: str, *, actor_id: str) -> CaseRecord:
        """MDM: take a handoff that is waiting to be picked up.

        Preconditions: the handoff is ready and nobody has picked it up, else
        `not_awaiting_pickup`; `actor_id` is an MDM Specialist in the tenant that owns the case,
        else `not_permitted`."""
        ...
