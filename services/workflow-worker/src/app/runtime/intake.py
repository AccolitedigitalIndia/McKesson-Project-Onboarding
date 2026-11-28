"""Accepting an event: what the listener does between the request and the inbox.

The input is the canonical envelope (``app.schemas.EventIn``), already shaped by the integration
layer. An event is accepted in one transaction:

1. its definition is found by ``event_type`` (config.event_definition), or it is refused;
2. its ``status`` is checked against the definition: required and allowed if the definition has
   statuses, refused if it has none;
3. the event goes into the inbox once (the dedupe key), as the whole envelope;
4. a definition with an approved trigger **starts** an onboarding: the subject must be an
   opportunity id and a customer type is needed. The case is created pinned to the current
   published version of the workflow for that customer type, and ``values`` become version 1 of
   its values (every key a data field, every value of its type, or the whole event is refused);
5. any other event is tied to the onboarding its subject names. If there is none yet it is still
   stored: it may have arrived before its start event, and the consumer tries again;
6. the consumer is woken.

The listener decides nothing about the workflow: no step starts here. It records what happened and
the controller, reading the inbox, decides what follows. Nothing in this module logs an envelope
or a value: ids, event types and field keys only (ADR-0005).
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from typing import Any

from onboard_logging import get_logger

from app.errors import ApiError
from app.repository.intake import Definition, IntakeRepository, coerce
from app.schemas import EventIn

log = get_logger(__name__)


@dataclass(frozen=True)
class Accepted:
    inbox_uid: uuid.UUID
    duplicate: bool
    onboarding_case_uid: uuid.UUID | None
    started: bool = False


def _check_status(definition: Definition, status: str | None) -> None:
    if definition.statuses is None:
        if status is not None:
            raise ApiError(422, "status_not_allowed", "This event type takes no status")
        return
    if status not in definition.statuses:
        raise ApiError(
            422, "invalid_status", f"status must be one of: {', '.join(definition.statuses)}"
        )


async def _start(
    repo: IntakeRepository, definition: Definition, event: EventIn
) -> tuple[uuid.UUID, bool]:
    if event.subject.kind != "opportunity":
        raise ApiError(422, "subject_not_allowed", "A start event needs subject.opportunity_id")
    if event.customer_type is None:
        raise ApiError(422, "customer_type_required", "A start event needs customer_type")
    customer_type = await repo.customer_type_uid(event.customer_type)
    if customer_type is None:
        raise ApiError(422, "unknown_customer_type", "The customer type is not known")
    version = await repo.current_version_uid(customer_type)
    if version is None:
        raise ApiError(
            409, "no_workflow", "No published workflow version is assigned to this customer type"
        )
    fields = await repo.data_fields(list(event.values))
    unknown = sorted(set(event.values) - set(fields))
    stored = {k: coerce(fields[k].data_type, v) for k, v in event.values.items() if k in fields}
    wrong_type = sorted(k for k, s in stored.items() if s is None)
    if unknown or wrong_type:
        raise ApiError(
            422,
            "invalid_values",
            "values must be data fields of their type. "
            f"Unknown: {', '.join(unknown) or 'none'}. "
            f"Wrong type: {', '.join(wrong_type) or 'none'}",
        )
    case_uid, created = await repo.create_case(
        event.subject.ident, customer_type, version, definition.source_system
    )
    if created:
        for key, pair in stored.items():
            assert pair is not None  # checked above
            await repo.add_value(case_uid, fields[key], pair[0], pair[1], definition.source_system)
    return case_uid, created


async def _find_case(repo: IntakeRepository, event: EventIn) -> uuid.UUID | None:
    subject = event.subject
    if subject.kind == "opportunity":
        return await repo.case_by_opportunity(subject.ident)
    if subject.onboarding_id is not None:
        return await repo.case_by_uid(subject.onboarding_id)
    assert subject.external_ref is not None
    return await repo.case_by_external_ref(subject.external_ref.system, subject.external_ref.id)


def _envelope(event: EventIn) -> dict[str, Any]:
    """What is kept in the inbox: the envelope as sent, without what has its own columns."""
    return event.model_dump(mode="json", exclude={"event_type", "dedupe_key"}, exclude_none=True)


async def accept_event(repo: IntakeRepository, event: EventIn) -> Accepted:
    began = time.monotonic()
    definition = await repo.definition(event.event_type)
    if definition is None:
        log.warning("event_rejected", reason="unknown_event_type", event_type=event.event_type)
        raise ApiError(422, "unknown_event_type", "No event definition has this event type")
    try:
        _check_status(definition, event.status)
    except ApiError as exc:
        log.warning("event_rejected", reason=exc.code, event_type=event.event_type)
        raise

    inbox_uid = await repo.insert_inbox(
        definition, event.dedupe_key, event.subject.system, event.subject.ident, _envelope(event)
    )
    if inbox_uid is None:
        existing, known_case = await repo.existing_inbox(event.dedupe_key)
        log.info(
            "event_duplicate_ignored",
            event_type=event.event_type,
            inbox_uid=str(existing),
            onboarding_case_uid=str(known_case) if known_case else None,
        )
        return Accepted(existing, True, known_case)

    started = False
    case_uid: uuid.UUID | None
    try:
        if await repo.starts_onboarding(definition.uid):
            case_uid, started = await _start(repo, definition, event)
        else:
            case_uid = await _find_case(repo, event)
    except ApiError as exc:
        log.warning("event_rejected", reason=exc.code, event_type=event.event_type)
        raise
    if case_uid is not None:
        await repo.attach_case(inbox_uid, case_uid)
    await repo.notify(inbox_uid)
    await repo.session.commit()

    if started:
        log.info(
            "onboarding_started",
            onboarding_case_uid=str(case_uid),
            event_type=event.event_type,
            value_fields=sorted(event.values),
        )
    log.info(
        "event_accepted",
        event_type=event.event_type,
        inbox_uid=str(inbox_uid),
        onboarding_case_uid=str(case_uid) if case_uid else None,
        started=started,
        unresolved=case_uid is None,
        duration_ms=round((time.monotonic() - began) * 1000, 2),
    )
    return Accepted(inbox_uid, False, case_uid, started)
