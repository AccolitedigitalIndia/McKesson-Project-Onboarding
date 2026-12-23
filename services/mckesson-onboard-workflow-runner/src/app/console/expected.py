"""Which events can supply what an onboarding is waiting for.

``workflow_engine`` says what a step still needs (an event, a decision, a value, an identifier ...).
Which *event* gives it is configuration: what each event type records is in
``config.event_prerequisite_action``. This matches the two. Pure: no database, no logging.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from workflow_engine.expectations import Need

from app.repository.view import EventRow


@dataclass
class Offer:
    """One event (with a status, if the event type has them) that would meet a need."""

    event_type: str
    status: str | None
    description: str | None
    for_steps: list[str] = field(default_factory=list)
    for_needs: list[str] = field(default_factory=list)
    # What the event has to carry for the need: the data fields it must set, and the types of
    # identifier it must give. Empty: it carries nothing.
    value_fields: list[str] = field(default_factory=list)
    identifier_types: list[str] = field(default_factory=list)

    @property
    def sends_values(self) -> bool:
        return bool(self.value_fields)

    @property
    def sends_identifiers(self) -> bool:
        return bool(self.identifier_types)


def _label(need: Need) -> str:
    out = f"{need.kind}: {need.key}"
    return f"{out} = {'/'.join(need.outcomes)}" if need.outcomes else out


def _actions(event: EventRow, action_type: str) -> list[dict[str, object]]:
    return [a for a in event.actions if a["action_type"] == action_type]


def _statuses(event: EventRow) -> list[str | None]:
    """The statuses the event takes, or None once if it has none."""
    return list(event.statuses) if event.statuses else [None]


def _allows(action: dict[str, object], param: str, key: str) -> bool:
    """Whether an action's list parameter (``fields``, ``types``) allows the key. Left out: any."""
    params = action["params"]
    assert isinstance(params, dict)
    allowed = params.get(param)
    return allowed is None or key in allowed


def offers_for(need: Need, catalog: list[EventRow]) -> list[tuple[EventRow, str | None]]:
    """(event, status) for each way an event could meet this need."""
    found: list[tuple[EventRow, str | None]] = []
    for event in catalog:
        if need.kind == "event" and event.event_type == need.key:
            found += [(event, s) for s in _statuses(event)]
        elif need.kind == "decision":
            for action in _actions(event, "record_decision"):
                params = action["params"]
                assert isinstance(params, dict)
                if params.get("kind") != need.key:
                    continue
                if params.get("outcome") is not None:
                    if not need.outcomes or params["outcome"] in need.outcomes:
                        found.append((event, None))
                else:  # the outcome is the event's status
                    for status in event.statuses or []:
                        if not need.outcomes or status in need.outcomes:
                            found.append((event, status))
        elif need.kind == "value" and not _actions(event, "create_onboarding"):
            # (a start event cannot be sent again) any record_values row that may write the field
            if any(_allows(a, "fields", need.key) for a in _actions(event, "record_values")):
                found += [(event, s) for s in _statuses(event)]
        elif need.kind == "identifier" and not _actions(event, "create_onboarding"):
            if any(_allows(a, "types", need.key) for a in _actions(event, "record_identifier")):
                found += [(event, s) for s in _statuses(event)]
    return found


def collect(
    needs_by_step: dict[str, list[Need]], catalog: list[EventRow], exclude: set[str]
) -> tuple[list[Offer], list[tuple[str, Need]]]:
    """The events to offer, and the needs that no configured event can meet.

    ``exclude`` are event types never offered (the ones that start an onboarding).
    """
    offers: dict[tuple[str, str | None], Offer] = {}
    unservable: list[tuple[str, Need]] = []
    for step, needs in needs_by_step.items():
        for need in needs:
            hits = [h for h in offers_for(need, catalog) if h[0].event_type not in exclude]
            if not hits and need.kind not in ("step", "task", "rule"):
                unservable.append((step, need))
            for event, status in hits:
                offer = offers.setdefault(
                    (event.event_type, status), Offer(event.event_type, status, event.description)
                )
                if step not in offer.for_steps:
                    offer.for_steps.append(step)
                if _label(need) not in offer.for_needs:
                    offer.for_needs.append(_label(need))
                if need.kind == "value" and need.key not in offer.value_fields:
                    offer.value_fields.append(need.key)
                if need.kind == "identifier" and need.key not in offer.identifier_types:
                    offer.identifier_types.append(need.key)
    return sorted(offers.values(), key=lambda o: (o.event_type, o.status or "")), unservable
