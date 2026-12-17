"""The factory that builds an adapter operation from the name in an action and its inputs.

The same shape as the prerequisite actions and the senders: a class registered for the operation's
``key``, the inputs checked against that class's ``inputs_model``, an instance holding the checked
inputs and the client for that system. The factory is an object: the app owns one, tests build their
own, and a new operation is a class plus one ``register`` call; a real system replaces the simulated
client by registering with another.

``operations`` is what the executor may send: a ``call_adapter`` row for an operation that is not
registered (Okta, DocuSign, Salesforce ... are not written) is **left pending**, untouched, and uses
no attempt. Nothing is refused or lost; it waits for its operation.
"""

from __future__ import annotations

from typing import Any, TypeVar

from pydantic import ValidationError

from app.adapters.base import AdapterOperation
from app.adapters.contact_email import RuleReader
from app.clients import ServiceClients
from app.executor.base import PermanentFailure

Op = TypeVar("Op", bound=AdapterOperation)


class AdapterFactory:
    def __init__(self) -> None:
        self._registry: dict[str, tuple[type[AdapterOperation], Any]] = {}
        # ``manual``: an operation that makes a decision raises a human task instead of calling
        # its (simulated) system. See ``HumanTask`` in base.py.
        self.manual = False
        # A ``timed`` operation (a lookup) gets this long per try, and is tried twice: the flow's
        # "timeout 60 s, one retry". Set by ``default_adapters`` from the settings.
        self.lookup_timeout_seconds = 60.0

    def register(self, operation: type[Op], client: Any) -> type[Op]:
        """Make this class the one that runs for its ``key``, reaching its system through
        ``client``. An operation has one class: registering a second is a mistake."""
        if operation.key in self._registry:
            existing = self._registry[operation.key][0].__name__
            raise ValueError(f"{operation.key} already has an operation: {existing}")
        self._registry[operation.key] = (operation, client)
        return operation

    @property
    def operations(self) -> frozenset[str]:
        """The operations that can be called."""
        return frozenset(self._registry)

    def is_mock(self, key: str) -> bool | None:
        """Whether the operation is a mock (simulated), or None if no class is registered for it."""
        found = self._registry.get(key)
        return None if found is None else bool(found[0].mock)

    def create(self, key: str, inputs: dict[str, Any]) -> AdapterOperation:
        """The operation for an action, ready to ``call``. ``PermanentFailure`` if there is none or
        the inputs do not fit (the message names the fields, never their values)."""
        found = self._registry.get(key)
        if found is None:
            raise PermanentFailure(f"no adapter operation {key}")
        operation, client = found
        try:
            checked = operation.inputs_model.model_validate(inputs)
        except ValidationError as exc:
            fields = sorted({".".join(str(p) for p in e["loc"]) or "inputs" for e in exc.errors()})
            raise PermanentFailure(f"inputs not valid: {', '.join(fields)}") from None
        return operation(checked, client)


def default_adapters(
    mode: str,
    clients: ServiceClients,
    *,
    lookup_timeout_seconds: float = 60.0,
    contact_email_rules: RuleReader | None = None,
) -> AdapterFactory:
    """The adapters for a mode. ``off``: none, so every ``call_adapter`` row waits. ``simulated``:
    the lookups, answered by a simulation (for development: no real system is called)."""
    # TODO(adapter): a ``live`` mode with the real clients (LexisNexis, HIBCC, NPI), and the other
    # operation the snapshot names that has no class at all: okta.create_user_and_invite. Its rows
    # wait, ``pending``. (The Salesforce account number request, the DocuSign sends and the value
    # check are simulated.)
    factory = AdapterFactory()
    factory.lookup_timeout_seconds = lookup_timeout_seconds
    # The onboarding's own entities (S01) are real in every mode, ``off`` too: they are recorded by
    # our own services (case-service, user-service), and the onboarding cannot start without them.
    from app.adapters.onboarding import ENTITY_OPERATIONS, OnboardServices

    entities = OnboardServices(clients)
    for entity_operation in ENTITY_OPERATIONS:
        factory.register(entity_operation, entities)
    # The contact email check is real too (it asks user-service), in every mode: the release waits
    from app.adapters.contact_email import ContactEmailCheck, ContactEmailClient, PinnedRules

    factory.register(
        ContactEmailCheck, ContactEmailClient(clients.users, contact_email_rules or PinnedRules())
    )
    if mode in ("simulated", "manual"):
        # ``manual`` registers the same operations; the executor then raises a human task for each
        # one that makes a decision, instead of letting the simulation answer (see HumanTask)
        factory.manual = mode == "manual"
        from app.adapters.augmentation import ScoreAugmentation
        from app.adapters.classifier import IntakeClassify, SimulatedClassifierClient
        from app.adapters.documents import DocumentCheck, SimulatedDocumentClient
        from app.adapters.lookups import (
            HibccLookup,
            HibccRequestHin,
            LexisNexisLookup,
            NpiLookup,
        )
        from app.adapters.requests import (
            CompleteAccount,
            RequestAccountNumber,
            SendDeclarations,
            SendPrefilledForm,
            SimulatedRequestClient,
        )
        from app.adapters.simulated import SimulatedLookupClient, SimulatedScoreClient
        from app.adapters.values import CheckValue, SimulatedValueClient

        client = SimulatedLookupClient()
        for operation in (LexisNexisLookup, HibccLookup, HibccRequestHin, NpiLookup):
            factory.register(operation, client)
        factory.register(ScoreAugmentation, SimulatedScoreClient())
        factory.register(DocumentCheck, SimulatedDocumentClient())
        factory.register(IntakeClassify, SimulatedClassifierClient())
        factory.register(CheckValue, SimulatedValueClient())
        for request in (RequestAccountNumber, CompleteAccount, SendPrefilledForm, SendDeclarations):
            factory.register(request, SimulatedRequestClient())
    return factory
