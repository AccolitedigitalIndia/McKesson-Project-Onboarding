"""Accepting an event: what the listener does between the request and the inbox.

The input is the canonical envelope (``app.schemas.EventIn``), already shaped by the integration
layer. An event is accepted in one transaction:

1. its definition is found by ``event_type`` (config.event_definition), or it is refused;
2. its ``status`` is checked against the definition: required and allowed if the definition has
   statuses, refused if it has none;
2b. if the definition has a duplicate rule (``runtime/dedupe.py``), the runner builds the
   ``dedupe_key`` from the fields the rule names; without a rule the sender's key is used;
3. a timer that was cancelled (its step finished or restarted) is answered and not stored;
   otherwise the event goes into the inbox once (the dedupe key), as the whole envelope;
4. the **prerequisite actions** of the event type run, in order (``prerequisites.py``, built by the
   ``ActionFactory`` of ``actions/``): create the
   tenant, the onboarding and the contact's user, record values or a decision, add an external ref.
   They are rows of
   ``config.event_prerequisite_action``, so what happens for an event is configuration, changed
   without a deployment. An event type with no rows just has its onboarding looked up from the
   subject: if there is none yet it is still stored, parked with no case, because it may have
   arrived before its start event. The event that creates the case links every parked event of the
   same subject to it, in the same transaction (``link_parked_events``), and one that never finds
   its case expires (``runtime/no_case.py``);
5. the consumer is woken.

The listener decides nothing about the workflow: no step starts here. It records what happened and
the controller, reading the inbox, decides what follows. Nothing in this module logs an envelope
or a value: ids, event types and field keys only (ADR-0005).
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass
from typing import Any

from mckesson_logging import get_logger

from app.clients import ServiceUnavailable
from app.errors import ApiError
from app.repository.intake import CallerKind, Definition, IntakeRepository
from app.runtime.actions import ActionFactory
from app.runtime.dedupe import (
    DedupeRule,
    DedupeRuleInvalid,
    build_key,
    correction_key,
    parse_rule,
    value_part_keys,
)
from app.runtime.prerequisites import run_prerequisites
from app.schemas import EventIn

log = get_logger(__name__)


@dataclass(frozen=True)
class Accepted:
    inbox_uid: uuid.UUID | None
    duplicate: bool
    onboarding_case_uid: uuid.UUID | None
    started: bool = False
    tenant_uid: uuid.UUID | None = None
    ignored_reason: str | None = None  # stored, but nothing was done for it (see check_start_event)
    ignored: bool = False  # a cancelled timer: answered, not stored


def _check_status(definition: Definition, status: str | None) -> None:
    if definition.statuses is None:
        if status is not None:
            raise ApiError(422, "status_not_allowed", "This event type takes no status")
        return
    if status not in definition.statuses:
        raise ApiError(
            422, "invalid_status", f"status must be one of: {', '.join(definition.statuses)}"
        )


def _envelope(event: EventIn) -> dict[str, Any]:
    """What is kept in the inbox: the envelope as sent, without what has its own columns."""
    return event.model_dump(mode="json", exclude={"event_type", "dedupe_key"}, exclude_none=True)


async def _apply_dedupe_rule(
    repo: IntakeRepository, definition: Definition, event: EventIn
) -> tuple[EventIn, DedupeRule | None]:
    """The event with the ``dedupe_key`` its type's rule gives (the sender's key when there is no
    rule), and the rule. A rule the runner cannot apply is a configuration fault: logged at ERROR
    and answered 500, so it is noticed (the ingest retries a few times, then dead-letters)."""
    try:
        rule = parse_rule(definition.dedupe_rule)
        if rule is None:
            return event, None
        bad = await repo.non_public_value_keys(value_part_keys(rule))
        if bad:
            raise DedupeRuleInvalid(f"not usable in a duplicate key: {', '.join(bad)}")
    except DedupeRuleInvalid as exc:
        log.error(
            "dedupe_rule_invalid",
            category="domain_event",
            outcome="failure",
            event_type=event.event_type,
            reason=str(exc),
        )
        raise ApiError(
            500, "dedupe_rule_invalid", "The duplicate rule of this event type cannot be applied"
        ) from None
    return event.model_copy(update={"dedupe_key": build_key(rule, event)}), rule


async def accept_event(
    repo: IntakeRepository,
    event: EventIn,
    factory: ActionFactory,
    *,
    commit: bool = True,
    description: str | None = None,
    caller_kind: CallerKind,
) -> Accepted:
    began = time.monotonic()
    definition = await repo.definition(event.event_type)
    if definition is None:
        log.warning(
            "event_rejected",
            category="domain_event",
            outcome="rejected",
            reason="unknown_event_type",
            event_type=event.event_type,
        )
        raise ApiError(422, "unknown_event_type", "No event definition has this event type")
    try:
        _check_status(definition, event.status)
    except ApiError as exc:
        log.warning(
            "event_rejected",
            category="domain_event",
            outcome="rejected",
            reason=exc.code,
            event_type=event.event_type,
        )
        raise

    event, rule = await _apply_dedupe_rule(repo, definition, event)

    # A timer always names its onboarding. An event that does not (an outside system's, by its
    # own key) is never taken for a cancelled timer, and neither is one of another onboarding.
    if event.subject.onboarding_id is not None and await repo.is_cancelled_timer(
        event.dedupe_key, event.event_type, event.subject.onboarding_id
    ):
        log.info("event_ignored", reason="timer_cancelled", event_type=event.event_type)
        return Accepted(None, True, None, ignored=True)

    inbox_uid = await repo.insert_inbox(
        definition,
        event.dedupe_key,
        event.subject.system,
        event.subject.ident,
        _envelope(event),
        description,
    )
    if inbox_uid is None and rule is not None and rule.corrects:
        # the type counts a repeat as a correction: store it as a new event under the key and #n
        corrected = correction_key(event.dedupe_key, await repo.count_keys(event.dedupe_key))
        event = event.model_copy(update={"dedupe_key": corrected})
        inbox_uid = await repo.insert_inbox(
            definition,
            event.dedupe_key,
            event.subject.system,
            event.subject.ident,
            _envelope(event),
            description,
        )
        if inbox_uid is not None:
            log.info(
                "event_repeat_accepted_as_correction",
                category="domain_event",
                outcome="success",
                event_type=event.event_type,
                inbox_uid=str(inbox_uid),
            )
    if inbox_uid is None:
        existing, known_case, known_tenant = await repo.existing_inbox(event.dedupe_key)
        log.info(
            "event_duplicate_ignored",
            category="domain_event",
            outcome="skipped",
            event_type=event.event_type,
            dedupe_rule_applied=rule is not None,
            inbox_uid=str(existing),
            onboarding_case_uid=str(known_case) if known_case else None,
        )
        return Accepted(existing, True, known_case, False, known_tenant)

    try:
        ctx = await run_prerequisites(repo, definition, event, factory, caller_kind=caller_kind)
    except ApiError as exc:
        log.warning(
            "event_rejected",
            category="domain_event",
            outcome="rejected",
            reason=exc.code,
            event_type=event.event_type,
        )
        raise
    except ServiceUnavailable as exc:
        # a service the event needs did not answer: nothing is kept (the caller rolls back the
        # inbox row), and the sender retries. Every route called is idempotent.
        log.warning(
            "event_rejected",
            reason="service_unavailable",
            service=exc.service,
            event_type=event.event_type,
        )
        raise exc.to_api_error() from None
    if ctx.ignored_reason is not None:
        # an existing customer's start event: kept in the inbox for the record, never processed,
        # and no case, no consumer wake-up and no onboarding_started
        await repo.mark_inbox_ignored(inbox_uid, ctx.ignored_reason)
        if commit:
            await repo.session.commit()
        log.info(
            "event_ignored",
            event_type=event.event_type,
            reason=ctx.ignored_reason,
            inbox_uid=str(inbox_uid),
            existing_onboarding_case_uid=str(ctx.case_uid) if ctx.case_uid else None,
            duration_ms=round((time.monotonic() - began) * 1000, 2),
        )
        return Accepted(inbox_uid, False, None, False, None, ctx.ignored_reason)
    if ctx.case is not None:
        await repo.attach_case(inbox_uid, ctx.case)
        if ctx.created:
            # events about this subject that came before the event that made the case
            linked = await repo.link_parked_events(
                ctx.case,
                event.subject.system,
                event.subject.ident,
                except_uid=inbox_uid,
            )
            if linked:
                log.info(
                    "parked_events_linked",
                    category="domain_event",
                    outcome="success",
                    onboarding_case_uid=str(ctx.case.uid),
                    count=linked,
                )
    scheduled_delivered = await repo.mark_scheduled_delivered(
        event.dedupe_key, ctx.case_uid, event.event_type
    )
    await repo.notify(inbox_uid)
    if commit:
        await repo.session.commit()  # a caller that passes commit=False saves it with its own work

    if ctx.created:
        # tenant_created / user_created say what THIS try made in the user-service. A retry of an
        # event whose earlier try failed after those calls reports False: they were made by then.
        log.info(
            "onboarding_started",
            category="business",
            outcome="success",
            onboarding_case_uid=str(ctx.case_uid),
            tenant_uid=str(ctx.tenant_uid),
            event_type=event.event_type,
            value_fields=sorted(event.values),
            tenant_created=ctx.tenant_created,
            user_created=ctx.user_created,
        )
    log.info(
        "event_accepted",
        category="domain_event",
        outcome="success",
        event_type=event.event_type,
        inbox_uid=str(inbox_uid),
        onboarding_case_uid=str(ctx.case_uid) if ctx.case_uid else None,
        tenant_uid=str(ctx.tenant_uid) if ctx.tenant_uid else None,
        started=ctx.created,
        values_recorded=ctx.values_recorded,
        identifiers_recorded=ctx.identifiers_recorded,
        accounts_created=ctx.accounts_created,
        unresolved=ctx.case_uid is None,
        scheduled_delivered=scheduled_delivered,
        duration_ms=round((time.monotonic() - began) * 1000, 2),
    )
    return Accepted(inbox_uid, False, ctx.case_uid, ctx.created, ctx.tenant_uid)
