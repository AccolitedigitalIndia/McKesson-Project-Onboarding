"""LOCAL/DEV ONLY: the workflow tasks of a mock case, raised as the workflow engine raises them.

Author: Mehzabeen Malik

The engine's published workflow (release `onboarding_v2` version 2, migration WFR_0002,
`packages/python/mckesson-onboard-db/migrations/releases/onboarding_v2_2/100_workflow_v2.sql`,
flow v2.1) builds every step. Each `create_task` action there has a title, a role, the answers a
person may give and the event (and its status) each answer raises. `ENGINE_TASKS` copies those
definitions (titles, role keys, answers, events, note/owner/value rules and open questions) word
for word for steps 1 and 2, so the Command Center works the same tasks the engine will hand
it. Only the facts that raise them are worked out here from the mock case's state, since the
mock has no engine to keep them: see `raised_tasks`.

Not here yet: steps 3 to 7. The tasks of the later steps that the mock fixture carries
(`mock_case_details.json`) are worked as the Case Details prototype does (`TaskRecord.engine`
False).

When the engine-backed case source replaces the mock, this file goes: the source reads the tasks
from the workflow runner (`GET /tasks?onboarding_id=`) instead.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.cases.records import (
    AccountState,
    CaseRecord,
    InvitationState,
    TaskAnswerDef,
    TaskRecord,
)
from app.cases.rules import is_closed
from shared_api import CaseStatus, TaskStatus

# The engine's role keys (`RENAMED_ROLES`: the release says `sales.account_manager`, which the
# engine makes `bd.sales_ae` since ROLE_0004).
SALES = "bd.sales_ae"
TEAM_LEAD = "onboarding.team_lead"
SPECIALIST = "onboarding.specialist"
MDM = "mdm.specialist"
CREDIT = "credit.specialist"
GPO = "gpo.specialist"
PRIMARY = "primary"

CANCELLED = "command_center.onboarding.cancelled"
TERMINATED_BY_PERSON = "terminated_by_person"

# Q6 as the release words it on the 48 hour task (the 72 hour task has its own wording).
_Q6 = (
    "Open item Q6: who gets this task is not decided (the Onboarding Specialist, as in the flow, "
    "or the team lead, as in the 9 December definition)."
)


@dataclass(frozen=True)
class EngineTask:
    """A `create_task` action of the release: where it sits and what it offers."""

    key: str  # step code and action position, e.g. "S01-30"
    step: str
    title: str
    role: str
    answers: tuple[TaskAnswerDef, ...]
    user_type: str = "internal"
    open_question: str | None = None


def _lookup_failed(key: str, system: str) -> EngineTask:
    return EngineTask(
        key=key,
        step="S01",
        title=f"{system} lookup failed unexpectedly: check it, then choose what to do",
        role=TEAM_LEAD,
        answers=(
            TaskAnswerDef("retry", "Retry", event="onboard.setup.restarted"),
            TaskAnswerDef("ignore", "Ignore and continue", event="adapters.lookup.responded"),
        ),
    )


ENGINE_TASKS: dict[str, EngineTask] = {
    t.key: t
    for t in (
        # ── S01: the mandatory fields, the lookups and Sales review ──
        EngineTask(
            key="S01-11",
            step="S01",
            title="Mandatory fields are missing: correct them, or override with a reason",
            role=SALES,
            answers=(
                TaskAnswerDef(
                    "corrected",
                    "Fields corrected",
                    event="command_center.customer_data.corrected",
                    ask_values=(
                        "legal_name",
                        "address",
                        "primary_contact_email",
                        "specialty",
                        "location_count",
                    ),
                ),
                TaskAnswerDef(
                    "override",
                    "Override with a reason",
                    event="command_center.mandatory_fields.overridden",
                    requires_note=True,
                ),
            ),
        ),
        _lookup_failed("S01-20", "LexisNexis"),
        _lookup_failed("S01-21", "HIBCC"),
        _lookup_failed("S01-22", "NPI registry"),
        EngineTask(
            key="S01-30",
            step="S01",
            title=(
                "Sales review of what was found: release the case, run the lookups again, "
                "or cancel it"
            ),
            role=SALES,
            answers=(
                TaskAnswerDef(
                    "release",
                    "Release to the customer (the launch)",
                    event="command_center.case.released",
                ),
                TaskAnswerDef(
                    "rerun", "Run the lookups again", event="command_center.customer_data.corrected"
                ),
                TaskAnswerDef(
                    "cancel",
                    "Cancel the case",
                    event=CANCELLED,
                    reason=TERMINATED_BY_PERSON,
                    requires_note=True,
                ),
            ),
        ),
        # ── S02: the invitation, the owner and the shell account ──
        EngineTask(
            key="S02-5",
            step="S02",
            title="48 hours, no sign-in: reach out to the customer",
            role=SPECIALIST,
            answers=(TaskAnswerDef("contacted", "Customer contacted"),),
            open_question=_Q6,
        ),
        EngineTask(
            key="S02-6",
            step="S02",
            title="The invitation call failed: retry it, or terminate the case",
            role=SPECIALIST,
            answers=(
                TaskAnswerDef(
                    "retry",
                    "Retry the invitation",
                    event="command_center.invitation.resend_requested",
                ),
                TaskAnswerDef(
                    "terminate",
                    "Terminate the case",
                    event=CANCELLED,
                    reason=TERMINATED_BY_PERSON,
                    requires_note=True,
                ),
            ),
        ),
        EngineTask(
            key="S02-8",
            step="S02",
            title="72 hours: the invitation link is locked out. Resend it, or terminate the case",
            role=SPECIALIST,
            answers=(
                TaskAnswerDef(
                    "resend",
                    "Resend the invitation",
                    event="command_center.invitation.resend_requested",
                ),
                TaskAnswerDef(
                    "terminate",
                    "Terminate the case",
                    event=CANCELLED,
                    reason=TERMINATED_BY_PERSON,
                    requires_note=True,
                ),
            ),
            open_question=(
                "Open item Q6: who gets this task is not decided (the Onboarding Specialist, as "
                "in the flow, or the team lead). Who contacts the customer after 72 hours is also "
                "open."
            ),
        ),
        EngineTask(
            key="S02-9",
            step="S02",
            title="Assign the case: pick the Onboarding Specialist who owns it",
            role=TEAM_LEAD,
            answers=(
                TaskAnswerDef(
                    "assign",
                    "Assign an Onboarding Specialist as the case owner",
                    event="command_center.case.assigned",
                    ask_owner=True,
                    owner_role=SPECIALIST,
                ),
            ),
        ),
        EngineTask(
            key="S02-10",
            step="S02",
            title="Create the shell account (stub values) in SAP",
            role=MDM,
            answers=(
                TaskAnswerDef(
                    "created",
                    "Done: account created in SAP (the number is recorded when it comes back)",
                    event="command_center.shell_account.created",
                ),
            ),
            open_question=(
                "How the SAP account number gets back to OnBoard is not decided (a person typing "
                "it in, Salesforce or SAP through an integration, or OnBoard reading it). Open "
                "item Q9. Until then the number is sent as the event "
                "salesforce.account.number_returned by hand."
            ),
        ),
    )
}


# Facts the mock keeps per case, standing for what the engine would know.
MANDATORY_MISSING = "mandatory_fields_missing"
SHELL_CREATED = "shell_account_created_in_sap"


def lookup_failed_fact(system: str) -> str:
    return f"{system}_failed"


_LOOKUP_TASK = {"lexisnexis": "S01-20", "hibcc": "S01-21", "npi": "S01-22"}


def _task(
    case: CaseRecord,
    key: str,
    created_at: datetime,
    *,
    instance: int = 1,
    status: TaskStatus = TaskStatus.open,
    outcome: str | None = None,
    completed_by: str | None = None,
) -> TaskRecord:
    d = ENGINE_TASKS[key]
    return TaskRecord(
        id=f"{case.id}-{key}" + (f"-{instance}" if instance > 1 else ""),
        case_id=case.id,
        title=d.title,
        role=d.role,
        user_type=d.user_type,
        status=status.value,
        created_at=created_at,
        step=d.step,
        key=key,
        answers=d.answers,
        open_question=d.open_question,
        outcome=outcome,
        completed_by=completed_by,
        completed_at=created_at + timedelta(hours=4) if status is TaskStatus.done else None,
    )


def _released(case: CaseRecord) -> bool:
    return case.status is not CaseStatus.ready_for_review


def _live(case: CaseRecord) -> bool:
    return not is_closed(case)


def raised_tasks(
    case: CaseRecord,
    *,
    facts: Collection[str],
    answered: Mapping[str, int],
    names: Mapping[str, str],
    now: datetime,
) -> list[TaskRecord]:
    """The engine tasks the mock case has, open or (for what happened before the mock was
    loaded) done. `answered`: per task key, how many times it was answered here (those done tasks
    are kept by the source itself). Each open task stands for the engine's `when` fact:

    | Task   | Raised while                                                                 |
    | ------ | ---------------------------------------------------------------------------- |
    | S01-11 | the case awaits review and a mandatory field is missing                      |
    | S01-2x | the fields are settled and a lookup failed (until retried or ignored)        |
    | S01-30 | the case awaits review, nothing above is open (again after "run again")      |
    | S02-5  | the invitation went out 2 or more days ago and nobody signed in              |
    | S02-6  | the customer account could not be created, so no invitation went out        |
    | S02-8  | the invitation expired (the 72 hour lock-out)                                 |
    | S02-9  | the case was released and has no owner                                       |
    | S02-10 | the case was released and the shell account is not created yet              |
    """
    out: list[TaskRecord] = []
    born = now - timedelta(days=case.days_in_queue, hours=6)
    rep = names.get(case.sales_rep_id or "", "Sales")

    def open_(key: str, at: datetime = born) -> None:
        if key not in answered or key == "S01-30":
            out.append(_task(case, key, at, instance=answered.get(key, 0) + 1))

    def done(key: str, outcome: str, by: str, at: datetime = born) -> None:
        if key not in answered:
            out.append(
                _task(case, key, at, status=TaskStatus.done, outcome=outcome, completed_by=by)
            )

    if not _released(case):
        if _live(case):
            failed = next((s for s in _LOOKUP_TASK if lookup_failed_fact(s) in facts), None)
            if MANDATORY_MISSING in facts:
                open_("S01-11")
            elif failed:
                open_(_LOOKUP_TASK[failed])
            else:
                open_("S01-30")
        return out

    # Released: Sales' review is behind it.
    done("S01-30", ENGINE_TASKS["S01-30"].answers[0].label, rep, born - timedelta(days=1))
    if not _live(case):
        return out
    a = case.access
    if a.account is AccountState.provisioning_failed:
        open_("S02-6")
    elif a.invitation is InvitationState.expired:
        open_("S02-8")
    elif (
        a.invitation is InvitationState.sent
        and a.signed_in_days_ago is None
        and (a.invited_days_ago or 0) >= 2
    ):
        open_("S02-5")
    if case.owner_id is None:
        open_("S02-9")
    else:
        done("S02-9", ENGINE_TASKS["S02-9"].answers[0].label, "Onboarding Team Lead")
    early = case.status in (CaseStatus.in_progress, CaseStatus.waiting_on_customer)
    if early and SHELL_CREATED not in facts:
        open_("S02-10")
    elif not early:
        done("S02-10", ENGINE_TASKS["S02-10"].answers[0].label, "MDM")
    return out
