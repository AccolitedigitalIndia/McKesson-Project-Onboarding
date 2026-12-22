"""The factory that builds a prerequisite action from a configured row.

``config.event_prerequisite_action`` says *which* action (``action_type``) and *how* (``params``).
The factory turns that into an object that can run:

1. the class registered for the type (none: the type is configured but not written, 500
   ``action_not_implemented``);
2. the row's ``params`` checked against that class's ``params_model`` (a mistake: 500
   ``definition_invalid``, naming nothing of the event);
3. an instance of the class holding the checked parameters.

The factory is an object, not a module-level table: the app owns one, tests build their own, and a
new kind of action is a class plus one ``register`` call. Nothing else changes. Both errors are
configuration errors, logged with the event type and the row's position and never with the event.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, TypeVar

from mckesson_db.workflow_constants import EventActionType
from mckesson_logging import get_logger
from pydantic import ValidationError

from app.clients import ServiceClients
from app.errors import ApiError
from app.runtime.actions.base import ActionExecutor

log = get_logger(__name__)

E = TypeVar("E", bound=ActionExecutor)


class ActionFactory:
    def __init__(
        self,
        actions: Iterable[type[ActionExecutor]] = (),
        clients: ServiceClients | None = None,
    ) -> None:
        # given to every event's Context: the services that make the tenant and the case
        self.clients = clients
        self._registry: dict[EventActionType, type[ActionExecutor]] = {}
        for action in actions:
            self.register(action)

    def register(self, action: type[E]) -> type[E]:
        """Make this class the one that runs for its ``action_type``. Returns the class, so it also
        works as a decorator. A type can have one class: registering a second is a mistake."""
        kind = action.action_type
        if kind in self._registry:
            raise ValueError(f"{kind.value} already has an action: {self._registry[kind].__name__}")
        self._registry[kind] = action
        return action

    @property
    def types(self) -> frozenset[EventActionType]:
        """The kinds of action that can run. A configured row of any other kind is refused."""
        return frozenset(self._registry)

    def create(
        self, action_type: str, params: dict[str, Any], *, event_type: str, position: int
    ) -> ActionExecutor:
        """The action for a configured row, ready to ``execute``."""
        kind = EventActionType(action_type)  # the table's CHECK keeps this to the enum's values
        action = self._registry.get(kind)
        if action is None:
            log.error(
                "prerequisite_action_not_implemented",
                event_type=event_type,
                action_type=kind.value,
                position=position,
            )
            raise ApiError(
                500, "action_not_implemented", "A configured action for this event is not written"
            )
        try:
            checked = action.params_model.model_validate(params)
        except ValidationError:
            log.error(
                "prerequisite_action_params_invalid",
                event_type=event_type,
                action_type=kind.value,
                position=position,
            )
            raise ApiError(
                500, "definition_invalid", "A configured action for this event has bad parameters"
            ) from None
        return action(checked)
