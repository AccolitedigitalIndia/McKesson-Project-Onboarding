"""Running the prerequisite actions of an event: what the worker does before it passes it on.

Which actions run for an event type, in what order, and with which parameters, is **data**: rows of
``config.event_prerequisite_action``. Changing it is an edit of that table (the rows are authored
and approved like the rest of the configuration, and ``enabled`` is the kill switch). The worker
reads the rows for each event, so a change applies to the next event with **no deployment and no
restart**.

What an action *can* do is code: one class for each kind (``app.runtime.actions``), built from a
configured row by an ``ActionFactory``. A new kind is the one thing that needs a release; the
classes are generic so that new events rarely need one.

This module is the runner:

1. read the event type's enabled, approved rows, in position order;
2. have the factory build an action from **every** row first, so a row that names an action that is
   not written, or has bad parameters, refuses the event before anything is written;
3. look up the onboarding the event's subject names, for the actions that need one (and for an
   event with no actions at all);
4. run the actions in order, each seeing what the ones before it found or made.

They run in the transaction that stores the event in the inbox, so they all happen or none does. An
action only writes facts about the world (a tenant, an onboarding, a user, a value or a decision).
The step state, the status and the outbox are the controller's: it is the only writer of those.
Every runtime row carries the tenant of its onboarding.

Nothing here logs an envelope or a value: ids, event types, action types and field keys only.
"""

from __future__ import annotations

from mckesson_logging import get_logger

from app.repository.intake import CallerKind, CaseRef, Definition, IntakeRepository
from app.runtime.actions import ActionExecutor, ActionFactory, Context
from app.schemas import EventIn

log = get_logger(__name__)


async def _existing_onboarding(repo: IntakeRepository, event: EventIn) -> CaseRef | None:
    subject = event.subject
    if subject.kind == "opportunity":
        return await repo.case_by_opportunity(subject.ident)
    if subject.onboarding_id is not None:
        return await repo.case_by_uid(subject.onboarding_id)
    assert subject.external_ref is not None
    return await repo.case_by_external_ref(subject.external_ref.system, subject.external_ref.id)


async def run_prerequisites(
    repo: IntakeRepository,
    definition: Definition,
    event: EventIn,
    factory: ActionFactory,
    *,
    caller_kind: CallerKind,
) -> Context:
    """Run the event type's actions in order. Returns what they found or made.

    ``create_tenant`` and ``create_onboarding`` replace the onboarding found from the subject with
    the ones they make or find.
    """
    rows = await repo.prerequisite_actions(definition.uid)
    actions: list[ActionExecutor] = [
        factory.create(
            row.action_type, row.params, event_type=event.event_type, position=row.position
        )
        for row in rows
    ]
    ctx = Context(
        repo=repo,
        event=event,
        definition=definition,
        clients=factory.clients,
        caller_kind=caller_kind,
    )
    existing = await _existing_onboarding(repo, event)
    if existing is not None:
        ctx.case_uid, ctx.tenant_uid = existing.uid, existing.tenant_uid
    for action in actions:
        await action.execute(ctx)
        log.info(
            "prerequisite_action_done",
            event_type=event.event_type,
            action_type=action.action_type.value,
            onboarding_case_uid=str(ctx.case_uid) if ctx.case_uid else None,
            tenant_uid=str(ctx.tenant_uid) if ctx.tenant_uid else None,
        )
        if ctx.ignored_reason is not None:
            break  # the event is ignored: nothing after the gate may create anything
    return ctx
