"""Types shared by the Okta event processors: the parsed event, the result and the protocol."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import Any, ClassVar, Protocol


class EventResult(StrEnum):
    """What a processor did with one event."""

    APPLIED = "applied"  # data changed
    NOOP = "noop"  # understood, nothing to change (repeat, unknown user, failed outcome, ...)
    IGNORED = "ignored"  # no processor handles this event type


@dataclass(frozen=True, slots=True)
class OktaEvent:
    """One event from an Okta event hook batch, reduced to the fields processors need.

    Only ids and outcomes are kept: never copy emails or names (alternateId) onto this object.
    """

    event_id: str | None
    event_type: str
    result: str | None
    okta_user_id: str | None
    published: str | None

    @classmethod
    def from_raw(cls, raw: dict[str, Any]) -> OktaEvent:
        outcome = raw.get("outcome")
        result = outcome.get("result") if isinstance(outcome, dict) else None
        event_type = raw.get("eventType")
        event_id = raw.get("uuid")
        published = raw.get("published")
        return cls(
            event_id=event_id if isinstance(event_id, str) else None,
            event_type=event_type if isinstance(event_type, str) else "",
            result=result if isinstance(result, str) else None,
            okta_user_id=_target_user_id(raw),
            published=published if isinstance(published, str) else None,
        )


def _target_user_id(raw: dict[str, Any]) -> str | None:
    """The Okta id of the user the event is about (the `User` target), if there is one."""
    targets = raw.get("target")
    if isinstance(targets, list):
        for target in targets:
            if isinstance(target, dict) and target.get("type") == "User":
                value = target.get("id")
                return value if isinstance(value, str) else None
    return None


class EventProcessor(Protocol):
    """Handles one or more Okta event types.

    A processor that raises makes the route answer 5xx so Okta redelivers the event, so it must be
    safe to run twice for the same event.
    """

    event_types: ClassVar[tuple[str, ...]]

    async def process(self, event: OktaEvent) -> EventResult: ...
