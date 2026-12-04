"""The processor registry and factory.

Add support for a new Okta event type by writing a processor class and decorating it::

    @register
    class UserSuspendedProcessor:
        event_types = ("user.lifecycle.suspend",)

        async def process(self, event: OktaEvent) -> EventResult: ...

then import its module in `app/okta_events/processors/__init__.py` (a module that is never imported
never registers). The route needs no change.

TODO: processors are a stopgap. All Okta events should be driven by the workflow engine; handling
them here bypasses it, which can leave a user's state out of step with their workflow. Move each
processor into the engine once it exists (see `app/routes/okta_events.py`).
"""

from __future__ import annotations

import time
from typing import ClassVar, TypeVar

from app.logging import get_logger
from app.okta_events.base import EventProcessor, EventResult, OktaEvent

log = get_logger(__name__)

_P = TypeVar("_P", bound=type[EventProcessor])

_REGISTRY: dict[str, EventProcessor] = {}


class _IgnoreProcessor:
    """Fallback for event types nobody handles: logged by the factory, otherwise untouched."""

    event_types: ClassVar[tuple[str, ...]] = ()

    async def process(self, event: OktaEvent) -> EventResult:
        return EventResult.IGNORED


DEFAULT_PROCESSOR: EventProcessor = _IgnoreProcessor()


def register(cls: _P) -> _P:
    """Class decorator: register one instance of `cls` for each of its `event_types`."""
    instance = cls()
    for event_type in cls.event_types:
        if event_type in _REGISTRY:
            raise ValueError(f"Okta event type {event_type!r} already has a processor")
        _REGISTRY[event_type] = instance
    return cls


def get_processor(event_type: str) -> EventProcessor:
    """The processor for `event_type`, or the ignoring default when none is registered."""
    return _REGISTRY.get(event_type, DEFAULT_PROCESSOR)


async def dispatch(event: OktaEvent) -> EventResult:
    """Run the event through its processor, logging the outcome and duration.

    A processor error is logged (`result=failed`, with exception info) and re-raised, so the
    route still answers 5xx and Okta redelivers; nothing is swallowed here.
    """
    processor = get_processor(event.event_type)
    started = time.perf_counter()
    try:
        result = await processor.process(event)
    except Exception:
        log.error(
            "okta_event_processed",
            event_type=event.event_type,
            event_id=event.event_id,
            processor=type(processor).__name__,
            result="failed",
            duration_ms=round((time.perf_counter() - started) * 1000, 2),
            exc_info=True,
        )
        raise
    log.info(
        "okta_event_processed",
        event_type=event.event_type,
        event_id=event.event_id,
        processor=type(processor).__name__,
        result=result.value,
        duration_ms=round((time.perf_counter() - started) * 1000, 2),
    )
    return result
