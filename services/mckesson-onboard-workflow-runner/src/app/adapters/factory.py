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
from app.adapters.live import LiveAdapters
from app.clients import ServiceClients
from app.executor.base import PermanentFailure

Op = TypeVar("Op", bound=AdapterOperation)


class AdapterFactory:
    def __init__(self) -> None:
        self._registry: dict[str, tuple[type[AdapterOperation], Any]] = {}
        self._live: set[str] = set()
        # ``manual``: an operation that makes a decision raises a human task instead of calling
        # its (simulated) system. See ``HumanTask`` in base.py. A live operation calls its real
        # system in every mode.
        self.manual = False
        # A ``timed`` operation (a lookup) gets this long per try, and is tried twice: the flow's
        # "timeout 60 s, one retry". Set by ``default_adapters`` from the settings.
        self.lookup_timeout_seconds = 60.0

    def register(self, operation: type[Op], client: Any, *, live: bool = False) -> type[Op]:
        """Make this class the one that runs for its ``key``, reaching its system through
        ``client``. An operation has one class: registering a second is a mistake. ``live``: the
        client calls the real system."""
        if operation.key in self._registry:
            existing = self._registry[operation.key][0].__name__
            raise ValueError(f"{operation.key} already has an operation: {existing}")
        self._registry[operation.key] = (operation, client)
        if live:
            self._live.add(operation.key)
        return operation

    @property
    def live_operations(self) -> frozenset[str]:
        return frozenset(self._live)

    def is_live(self, key: str) -> bool:
        """Whether the operation calls its real system (and so is never answered by a person)."""
        return key in self._live

    def failure_answer(self, key: str) -> tuple[str, str] | None:
        """``(event type, field)`` of the answer that says this operation failed, or None when the
        workflow does not model its failure. Read from the class: the inputs are not needed."""
        found = self._registry.get(key)
        if found is None:
            return None
        operation = found[0]
        field = operation.failed_field()
        if operation.response_event is None or field is None:
            return None
        return operation.response_event, field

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
    live: LiveAdapters | None = None,
    *,
    lookup_timeout_seconds: float = 60.0,
) -> AdapterFactory:
    """The adapters for a mode. ``off``: none, so every ``call_adapter`` row waits. ``simulated``:
    the lookups, answered by a simulation (for development: no real system is called).

    ``live``: the systems that are called for real, whatever the mode (the NPI registry so far).
    Each replaces its simulated operation; the rest follow ``mode``.

    ``clients``: our own services (case-service, user-service), which record the onboarding's
    entities. They are not third-party systems and have no fallback: ``live`` is for the outside
    world (the integration framework, ADR-0011), ``clients`` for the records we own."""
    # TODO(adapter): real clients for LexisNexis and HIBCC (the NPI registry is live), and the other
    # operation the snapshot names that has no class at all: okta.create_user_and_invite. Its rows
    # wait, ``pending``. (The Salesforce account number request, the DocuSign sends and the value
    # check are simulated.)
    live = live or LiveAdapters()
    factory = AdapterFactory()
    factory.lookup_timeout_seconds = lookup_timeout_seconds
    # The onboarding's own entities (S01) are real in every mode, ``off`` too: they are recorded by
    # our own services (case-service, user-service), and the onboarding cannot start without them.
    from app.adapters.onboarding import ENTITY_OPERATIONS, OnboardServices

    entities = OnboardServices(clients)
    for entity_operation in ENTITY_OPERATIONS:
        factory.register(entity_operation, entities)
    # The contact email check is real too (plain validation, no system), in every mode: the release
    # waits for it
    from app.adapters.contact_email import ContactEmailCheck

    factory.register(ContactEmailCheck, None)

    if live.npi is not None:
        from app.adapters.npi.operation import NpiRegistryLookup

        factory.register(NpiRegistryLookup, live.npi, live=True)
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
            SendCustomerSuccessSetup,
            SendDeclarations,
            SendPrefilledForm,
            SendTechnologySetup,
            SimulatedRequestClient,
            UnlockAccount,
        )
        from app.adapters.signatures import SignatureCheck, SimulatedSignatureClient
        from app.adapters.simulated import SimulatedLookupClient, SimulatedScoreClient
        from app.adapters.values import CheckValue, SimulatedValueClient

        client = SimulatedLookupClient()
        lookups: tuple[type[AdapterOperation], ...] = (
            LexisNexisLookup,
            HibccLookup,
            HibccRequestHin,
        )
        if live.npi is None:
            lookups += (NpiLookup,)
        for operation in lookups:
            factory.register(operation, client)
        factory.register(ScoreAugmentation, SimulatedScoreClient())
        factory.register(DocumentCheck, SimulatedDocumentClient())
        factory.register(SignatureCheck, SimulatedSignatureClient())
        factory.register(IntakeClassify, SimulatedClassifierClient())
        factory.register(CheckValue, SimulatedValueClient())
        for request in (
            RequestAccountNumber,
            CompleteAccount,
            UnlockAccount,
            SendPrefilledForm,
            SendDeclarations,
            SendTechnologySetup,
            SendCustomerSuccessSetup,
        ):
            factory.register(request, SimulatedRequestClient())
    return factory
