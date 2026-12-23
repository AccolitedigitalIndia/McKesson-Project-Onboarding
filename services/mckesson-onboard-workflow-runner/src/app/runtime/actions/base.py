"""The pieces every prerequisite action is made of: its context, its parameters and its interface.

An action is a class. It declares which ``EventActionType`` it is (``action_type``) and the model
its parameters must fit (``params_model``), and it does its work in ``execute``. The factory
(``factory.py``) builds one from a configured row: it picks the class by the row's type, checks the
row's ``params`` against ``params_model``, and hands the checked object to the class. So an action
never sees raw, unchecked configuration, and never has to look itself up.

What the actions of one event share is the ``Context``: the event, what the actions before this one
found or made (the tenant, the onboarding), and the counts the listener logs.
"""

from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import ClassVar

from mckesson_db.workflow_constants import EventActionType
from mckesson_logging import get_logger
from pydantic import BaseModel, ConfigDict

from app.clients import ServiceClients
from app.errors import ApiError
from app.repository.intake import CallerKind, CaseRef, Definition, IntakeRepository
from app.schemas import EventIn

log = get_logger(__name__)


@dataclass
class Context:
    """What the actions of one event share. Actions read it and fill it in, in order."""

    repo: IntakeRepository
    event: EventIn
    definition: Definition
    # the services that own the tenant, the case and its records (None: an action that needs
    # them is a wiring mistake, 500)
    clients: ServiceClients | None = None
    case_uid: uuid.UUID | None = None
    tenant_uid: uuid.UUID | None = None
    created: bool = False  # this event created the onboarding
    tenant_created: bool = False  # this try made it (a retry finds it: False)
    user_created: bool = False  # this try made it (a retry finds it: False)
    values_recorded: int = 0
    identifiers_recorded: int = 0
    accounts_created: int = 0
    # set by ``check_start_event``: the event is stored but nothing more happens for it
    ignored_reason: str | None = None
    # who posted the event: "system" (Salesforce, the executor's own re-run, a schedule),
    # "super_tenant" (a person who sees every tenant) or "scoped_person" (a signed-in person whose
    # scope is LIMITED, forwarded by a BFF): only the last may not link a contact to a tenant.
    caller_kind: CallerKind = "system"

    @property
    def scoped_person(self) -> bool:
        return self.caller_kind == "scoped_person"

    @property
    def case(self) -> CaseRef | None:
        if self.case_uid is None or self.tenant_uid is None:
            return None
        return CaseRef(self.case_uid, self.tenant_uid)

    def require_clients(self) -> ServiceClients:
        if self.clients is None:
            raise ApiError(500, "services_not_configured", "The runner has no service clients")
        return self.clients

    def require_tenant(self, action: EventActionType) -> uuid.UUID:
        """The tenant the action works in: ``create_tenant``'s, or the onboarding's own.

        Without one the event type is configured wrongly (the action is placed before the one that
        makes the tenant, or that one is missing), which is a configuration error, not the sender's.
        """
        if self.tenant_uid is None:
            log.error(
                "prerequisite_action_needs_tenant",
                action_type=action.value,
                event_type=self.event.event_type,
            )
            raise ApiError(
                500,
                "definition_invalid",
                f"{action.value} needs create_tenant before it for this event type",
            )
        return self.tenant_uid

    def require_onboarding(self) -> CaseRef:
        """The onboarding the action works on. Without one the event cannot be taken yet: the
        sender is told, and tries again, which gives a start event time to arrive."""
        case = self.case
        if case is None:
            raise ApiError(
                409, "onboarding_not_found", "The event names no onboarding that exists yet"
            )
        return case


class NoParams(BaseModel):
    """The parameters of an action that takes none. Anything given is a mistake."""

    model_config = ConfigDict(extra="forbid")


class ActionExecutor(ABC):
    """One kind of prerequisite action. Subclasses set ``action_type`` and ``params_model``.

    Declare ``params`` on the subclass with the model's type, so ``self.params`` is typed::

        class RecordValues(ActionExecutor):
            action_type = EventActionType.RECORD_VALUES
            params_model = RecordValuesParams
            params: RecordValuesParams
    """

    action_type: ClassVar[EventActionType]
    params_model: ClassVar[type[BaseModel]] = NoParams

    def __init__(self, params: BaseModel) -> None:
        self.params = params

    @abstractmethod
    async def execute(self, ctx: Context) -> None:
        """Do the work, in the transaction of the event. Raise ``ApiError`` to refuse the event."""
