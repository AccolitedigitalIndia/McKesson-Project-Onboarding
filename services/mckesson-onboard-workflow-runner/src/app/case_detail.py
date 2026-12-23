"""What Step 1 produced for a case, for the full case view (MPL-1078).

``build_case_detail`` reads the case, its engine facts (``derive_steps`` over the pinned snapshot
and the saved state, as ``console.service.workflow_detail`` does), its numbers, its status history
and the notes of its tasks. Nothing is stored: readiness and the lookup summary are derived on
every read.

What it never carries: a lookup result's values (only, per source, whether it answered, did not
answer in time, or knew the customer, and the NAMES of the fields it disagrees on), and any value
of a data field (only the NAMES of the mandatory fields with no value). A task's ``completed_by``
is shown only when it is a user uid or a system label, never free text a caller typed. The notes
are the people's: a task the runner closed itself (``SYSTEM_LABELS``, for example a dead-lettered
action resolved by its replay) is left out, and so is a task the viewer may not see
(``visibility.task_condition``).

The rules are pure functions (``readiness``, ``lookup_summary``, ``conflicting_fields``,
``missing_fields``, ``pick_hin``, ``safe_by``) so they are tested without a database.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from collections.abc import Iterable, Mapping
from datetime import datetime
from typing import Any, Literal

from mckesson_logging import get_logger
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from workflow_engine.rules import NoRules
from workflow_engine.snapshot import SnapshotError, parse_snapshot
from workflow_engine.steps import derive_steps

from app.case_boundaries import (
    ClockDetail,
    Handoff,
    StatusStep,
    ValueChange,
    build_boundaries,
)
from app.errors import ApiError
from app.repository.identifiers import IdentifierRow, TenantIdRepository
from app.repository.view import ViewRepository
from app.visibility import Viewer, task_condition

log = get_logger(__name__)

Source = Literal["npi", "hibcc", "lexisnexis"]
Readiness = Literal["ready", "missing_fields", "not_enriched", "pending"]

# the three lookups of Step 1, each recorded in ``<source>_result`` (adapters/lookups.py)
SOURCES: tuple[Source, ...] = ("npi", "hibcc", "lexisnexis")
# the fact whose ``value_present`` leaves are the mandatory fields (the workflow's configuration)
MANDATORY_FACT = "mandatory_fields_present"
# the context line the engine writes on the Sales review: the mandatory fields with no value
MISSING_FIELDS_LINE = "Missing fields"
# who completed a task, when it is not a user uid: the labels the runner itself writes
SYSTEM_LABELS = frozenset({"system", "workflow engine", "controller", "local_runner"})
# a field name, as a lookup's ``mismatch`` lists it; anything else is dropped, never shown
_FIELD_NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
# statuses that carry a reason and a note (the latest hold or cancel)
_WITH_REASON = frozenset({"on_hold", "cancelled"})


class LookupSummary(BaseModel):
    source: Source
    answered: bool  # the system answered (found or not found)
    not_enriched: bool  # it did not answer in time, even on the second try
    matched: bool | None  # it knows the customer; None when it has not answered


class OverrideNote(BaseModel):
    task_id: uuid.UUID
    title: str
    outcome: str | None
    note: str | None
    by: str | None
    at: datetime | None


class CaseDetail(BaseModel):
    status: str
    status_reason: str | None = None  # the reason code key of the latest hold or cancel
    status_note: str | None = None
    owner_user_uid: uuid.UUID | None = None
    released: bool
    readiness: Readiness
    missing_fields: list[str] = []
    conflicting_fields: list[str] = []
    hin: str | None = None
    lookups: list[LookupSummary] = []
    notes: list[OverrideNote] = []
    # the edge of Step 1 (MPL-1067): see app/case_boundaries.py
    changes: list[ValueChange] = []
    status_history: list[StatusStep] = []
    clock: ClockDetail = ClockDetail()
    handoff: Handoff | None = None


# ---------------------------------------------------------------- pure rules
def readiness(facts: Mapping[str, bool]) -> Readiness:
    """``missing_fields`` while a mandatory field is missing (and not overridden); else
    ``not_enriched`` if a lookup did not answer; else ``ready`` once the lookups are done and the
    mandatory fields are present; else ``pending``."""
    if facts.get("mandatory_fields_missing"):
        return "missing_fields"
    if facts.get("lookups_not_enriched"):
        return "not_enriched"
    if facts.get("lookups_done") and facts.get("mandatory_fields_present"):
        return "ready"
    return "pending"


def _plain_json(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def lookup_summary(source: Source, result: Any) -> LookupSummary:
    """What a lookup's result says, without any of its values."""
    result = _plain_json(result)
    found = result if isinstance(result, dict) else None
    not_enriched = found is not None and found.get("not_enriched") is True
    answered = result is not None and not not_enriched
    flag = found.get("found") if found is not None else None
    matched = flag if answered and isinstance(flag, bool) else None
    return LookupSummary(
        source=source, answered=answered, not_enriched=not_enriched, matched=matched
    )


def conflicting_fields(results: Iterable[Any]) -> list[str]:
    """The fields some lookup's answer disagrees on (``mismatch``, adapters/lookups.py
    ``_differences``): names only, sorted, each once. A non-name entry is dropped."""
    names: set[str] = set()
    for result in results:
        result = _plain_json(result)
        if not isinstance(result, dict):
            continue
        mismatch = result.get("mismatch")
        if isinstance(mismatch, list):
            names.update(m for m in mismatch if isinstance(m, str) and _FIELD_NAME.match(m))
    return sorted(names)


def _value_present_leaves(expression: Any) -> list[str]:
    """The fields a condition tree tests with ``value_present``, in order, each once."""
    found: list[str] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for key, arg in node.items():
                if key == "value_present" and isinstance(arg, str):
                    if arg not in found:
                        found.append(arg)
                else:
                    walk(arg)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(expression)
    return found


def missing_fields(
    mandatory_expression: Any | None,
    values: Mapping[str, Any],
    latest_context: Mapping[str, Any] | None = None,
) -> list[str]:
    """The names of the mandatory fields with no value.

    The mandatory fields are the ``value_present`` leaves of the fact ``mandatory_fields_present``
    (the configuration). A workflow without that fact falls back to the ``Missing fields`` line the
    engine wrote on the newest task that has one ("a, b"), or nothing."""
    if mandatory_expression is not None:
        return [f for f in _value_present_leaves(mandatory_expression) if values.get(f) is None]
    line = (latest_context or {}).get(MISSING_FIELDS_LINE)
    if not isinstance(line, str):
        return []
    return [n for n in (p.strip() for p in line.split(",")) if _FIELD_NAME.match(n)]


def pick_hin(identifiers: Iterable[IdentifierRow]) -> str | None:
    """The customer's own HIN (not a child site's): a verified one first, else the first."""
    hins = [i for i in identifiers if i.id_type == "hin" and i.account_key is None]
    verified = [i for i in hins if i.status == "verified"]
    chosen = (verified or hins)[:1]
    return chosen[0].id_value if chosen else None


def safe_by(completed_by: str | None) -> str | None:
    """Who completed a task, only when it is a user uid or a label the runner writes: a free text
    name (``ApproveIn.actor`` from a caller with no person) could be personal data."""
    if completed_by is None:
        return None
    if completed_by in SYSTEM_LABELS:
        return completed_by
    try:
        return str(uuid.UUID(completed_by))
    except ValueError:
        return None


# ---------------------------------------------------------------- the read
async def _status_reason(
    session: AsyncSession, case_uid: uuid.UUID, status: str
) -> tuple[str | None, str | None]:
    """The reason code key and the note of the move to the case's current status, when that is a
    hold or a cancel. The history row keeps the reason as a ``config.reason_code`` uid (the
    configurator's); its key is the one the current ``case_status`` decision recorded, the one the
    move was made from (``repository/writes.py``), but only while that decision asks for this
    status (``reason_of``)."""
    if status not in _WITH_REASON:
        return None, None
    row = (
        await session.execute(
            text(
                "SELECT h.note, h.reason_code_uid IS NOT NULL, d.details ->> 'reason', d.outcome "
                "FROM runtime.onboarding_status_history h "
                "LEFT JOIN runtime.onboarding_case_decision d "
                "ON d.onboarding_case_uid = h.onboarding_case_uid AND d.kind = 'case_status' "
                "AND d.is_current AND d.onboarding_case_account_uid IS NULL "
                "WHERE h.onboarding_case_uid = :c AND h.to_status = :s "
                "ORDER BY h.changed_at DESC, h.created_at DESC LIMIT 1"
            ),
            {"c": case_uid, "s": status},
        )
    ).first()
    if row is None:
        return None, None
    return reason_of(status, has_reason=bool(row[1]), decided=row[3], key=row[2]), row[0]


def reason_of(
    to_status: str, *, has_reason: bool, decided: str | None, key: str | None
) -> str | None:
    """The reason key of the move to ``to_status``: the current decision's key, only when that
    decision is the one that asked for this status (``decided == to_status``). A newer request not
    applied yet (a cancel accepted while the case is on hold) has its own reason, not this move's:
    then None, never the other request's key."""
    if not has_reason or decided != to_status:
        return None
    return key


def notes_query(case_uid: uuid.UUID, viewer: Viewer) -> tuple[str, dict[str, Any]]:
    """The SQL of the notes: the tasks of the case with a completion note, completed by a person
    (not by the runner, ``SYSTEM_LABELS``), that the viewer may see."""
    role_sql, role_params = task_condition(viewer)
    sql = (
        "SELECT t.uid, t.title, t.outcome, t.completion_note, t.completed_by, t.completed_at "
        "FROM runtime.task t JOIN runtime.onboarding_case c ON c.uid = t.onboarding_case_uid "
        "WHERE t.onboarding_case_uid = :c AND t.completion_note IS NOT NULL "
        "AND (t.completed_by IS NULL OR t.completed_by <> ALL(CAST(:system AS text[]))) "
        f"AND {role_sql} "
        "ORDER BY t.completed_at DESC NULLS LAST, t.created_at DESC, t.uid"
    )
    return sql, {"c": case_uid, "system": sorted(SYSTEM_LABELS), **role_params}


async def _notes(session: AsyncSession, case_uid: uuid.UUID, viewer: Viewer) -> list[OverrideNote]:
    sql, params = notes_query(case_uid, viewer)
    found = await session.execute(text(sql), params)
    return [
        OverrideNote(task_id=r[0], title=r[1], outcome=r[2], note=r[3], by=safe_by(r[4]), at=r[5])
        for r in found
    ]


async def _latest_missing_line(session: AsyncSession, case_uid: uuid.UUID) -> dict[str, Any]:
    found = (
        await session.execute(
            text(
                "SELECT context FROM runtime.task WHERE onboarding_case_uid = :c "
                "AND (context ->> :k) IS NOT NULL ORDER BY created_at DESC, uid LIMIT 1"
            ),
            {"c": case_uid, "k": MISSING_FIELDS_LINE},
        )
    ).scalar_one_or_none()
    context = _plain_json(found)
    return context if isinstance(context, dict) else {}


async def build_case_detail(
    session: AsyncSession, case_uid: uuid.UUID, viewer: Viewer
) -> CaseDetail:
    """The detail of a case the caller may open (the route has checked it)."""
    started = time.perf_counter()
    status, owner, tenant_uid = (
        await session.execute(
            text(
                "SELECT status, owner_user_uid, tenant_uid FROM runtime.onboarding_case "
                "WHERE uid = :c"
            ),
            {"c": case_uid},
        )
    ).one()
    repo = ViewRepository(session)
    try:
        snapshot = parse_snapshot(await repo.snapshot_json(case_uid))
    except SnapshotError as exc:
        log.error("case_detail_snapshot_invalid", case_id=str(case_uid), problems=len(exc.problems))
        raise ApiError(409, "snapshot_invalid", "The pinned snapshot is not valid") from exc
    loaded = await repo.state(case_uid)
    # TODO(rules-engine): the same stand-in the controller and the console use.
    facts = derive_steps(snapshot, loaded.state, NoRules()).facts
    values = loaded.state.values
    try:
        mandatory: Any | None = snapshot.fact(MANDATORY_FACT).expression
        context: dict[str, Any] = {}
    except KeyError:
        mandatory = None
        context = await _latest_missing_line(session, case_uid)
    results = [values.get(f"{s}_result") for s in SOURCES]
    reason, note = await _status_reason(session, case_uid, status)
    notes = await _notes(session, case_uid, viewer)
    released = bool(facts.get("released"))
    edge = await build_boundaries(session, case_uid, tenant_uid, released=released)
    detail = CaseDetail(
        status=status,
        status_reason=reason,
        status_note=note,
        owner_user_uid=owner,
        released=released,
        readiness=readiness(facts),
        missing_fields=missing_fields(mandatory, values, context),
        conflicting_fields=conflicting_fields(results),
        hin=pick_hin(await TenantIdRepository(session).for_tenant(tenant_uid)),
        lookups=[lookup_summary(s, r) for s, r in zip(SOURCES, results, strict=True)],
        notes=notes,
        changes=edge.changes,
        status_history=edge.status_history,
        clock=edge.clock,
        handoff=edge.handoff,
    )
    log.info(
        "case_detail_read",
        case_id=str(case_uid),
        readiness=detail.readiness,
        released=detail.released,
        missing_count=len(detail.missing_fields),
        conflicting_count=len(detail.conflicting_fields),
        note_count=len(notes),
        change_count=len(detail.changes),
        clock_state=detail.clock.state,
        duration_ms=round((time.perf_counter() - started) * 1000),
    )
    return detail
