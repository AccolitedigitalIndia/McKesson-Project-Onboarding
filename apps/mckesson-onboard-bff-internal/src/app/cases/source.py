"""The seam between the Command Center and wherever onboarding cases live.

Routes and role rules only talk to `CaseSource`. `MockCaseSource` (a JSON fixture, in memory)
implements all of it; `DbCaseSource` implements the dashboard's part and opens the case page with
what the queue row gives (no contacts, history, tasks or review yet, and nothing to act on), so
neither changes when real data arrives.

Who may do what (role, case state) is decided in `app.cases.rules` before a source is asked to
change anything; a source still refuses a change its own data does not allow.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from datetime import datetime
from typing import Protocol

from app.cases.records import (
    CaseExtras,
    CaseRecord,
    IncomingRecord,
    StaffRecord,
    TaskRecord,
)
from mckesson_db.access import TenantScope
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

    async def cases(self, scope: TenantScope) -> Sequence[CaseRecord]:
        """The cases of the tenants `scope` allows (every case for the super tenant; none for no
        tenants). Every other method takes a case id and trusts the caller to have found the case
        through this list first: it does not check the tenant again."""
        ...

    async def incoming(self) -> Sequence[IncomingRecord]: ...

    async def last_synced_at(self) -> datetime | None:
        """When case data was last refreshed from Salesforce (None: unknown)."""
        ...

    async def identify(self, *, role: StaffRole, email: str) -> StaffRecord:
        """The staff record for the signed-in user acting in `role`.

        Raises `StaffNotFoundError` when there is none."""
        ...

    async def case_extras(self, case_id: str) -> CaseExtras:
        """Case Details: the customer's people, the activity history and the system-of-record
        links of one case. Raises `CaseNotFoundError` when there is no such case. The route has
        already checked that the caller may see the case."""
        ...

    # Tenancy (ADR-0008): every case, incoming practice and staff record carries the internal
    # tenant it belongs to (`tenant_uid`). A source returns all of them; the routes keep only
    # those the caller's tenants allow before any rule or action sees them.

    # Every action below changes a case. The route checks the caller and the case first, but
    # the case can change between that check and the call, so every implementation MUST re-check
    # its preconditions itself, atomically with the change (one lock, one transaction or one
    # conditional update), and raise `CaseActionRefusedError(reason)` when they no longer hold or
    # `CaseNotFoundError` when the case is gone. The route turns those into 409 and 404.

    async def assign_owner(
        self, case_id: str, owner_id: str, *, actor_id: str, assigner: TenantScope | None = None
    ) -> CaseRecord:
        """Team Lead: set or change the owner.

        Preconditions: the case is live (open and in onboarding), else `not_live`; `owner_id`
        is an Onboarding Specialist in the tenant that owns the case (a McKesson-tenant assigner may
        also pick one from the McKesson tenant), else `unknown_assignee`."""
        ...

    async def release(self, case_id: str, *, actor_id: str) -> CaseRecord:
        """Sales "Start onboarding": release a reviewed case. The case is then In Progress and
        the customer is invited in the same step (WF v2); the Team Lead assigns an owner alongside.

        Preconditions: the case is ready for review, else `not_ready_for_review`; `actor_id` is
        the case's sales rep, in the tenant that owns the case, else `not_your_case`. Open
        enrichment differences do not stop a release (WF v2.1): Sales sees them highlighted and
        decides."""
        ...

    # ── tasks ─────────────────────────────────────────────────────────────────────────────────
    # The same rule as the actions above: re-check the task's state atomically with the change.

    async def task_cases(self, role: StaffRole) -> Collection[str]:
        """The ids of the open cases that have an open task for `role`: what the dashboard lists
        beyond the role's own tabs. A source with no tasks returns none."""
        ...

    async def visible_case_ids(self, case_id: str | None = None) -> Collection[str] | None:
        """The ids of the cases the signed-in person may see under the task rules (the runner's
        `app/visibility.py`: a full-view role, the owner, a task for them, now or once). `None`: the
        source has no task rules (the mock), so the queue keeps every case of the caller's tenants.
        An empty collection means no case, never "no filter". `case_id` asks about that one case
        (a by-id path needs no more)."""
        ...

    async def tasks(self, case_id: str) -> Sequence[TaskRecord]:
        """Every task of one case, open and done, oldest first. Raises `CaseNotFoundError`."""
        ...

    async def answer_task(
        self,
        case_id: str,
        task_id: str,
        *,
        answer: str,
        actor_id: str,
        note: str | None = None,
        values: Mapping[str, str] | None = None,
        owner_id: str | None = None,
    ) -> TaskRecord:
        """Answer a task, as the engine's `POST /tasks/{id}/approve` does: the answer's event then
        moves the case (a release, an owner, a cancellation ...).
        Preconditions: the task is open, else `task_not_open`; the answer is one of its answers,
        else `unknown_answer`; what the answer asks for is given (`note_required`,
        `owner_required`, `answer_needs_value`); a new owner holds `owner_role` in the case's
        tenant, else `owner_not_allowed`. Raises `CaseNotFoundError` for an unknown case or task."""
        ...

    # ── Sales' review before the release ──────────────────────────────────────────────────────
    # Not in the published workflow (its review task has Release, Run the lookups again and
    # Cancel): the prototype's behaviour.

    async def settle_release_issue(
        self,
        case_id: str,
        issue_id: str,
        *,
        actor_id: str,
        override: bool,
        use_external: bool = False,
        note: str | None = None,
    ) -> CaseRecord:
        """Sales: settle a difference between the opportunity and the lookups. Resolve takes one
        of the two values for both; override keeps the opportunity's, with a reason.
        Preconditions: the case is ready for review, else `not_ready_for_review`; the actor is
        its sales rep, else `not_your_case`; the difference is open, else `already_settled`.
        Raises `CaseNotFoundError` for an unknown case or difference."""
        ...

    async def change_release_config(
        self, case_id: str, key: str, *, actor_id: str, value: str, reason: str
    ) -> CaseRecord:
        """Sales: change one onboarding setting the system preset. Preconditions as above;
        `value` is one of the setting's options, else `unknown_value`."""
        ...
