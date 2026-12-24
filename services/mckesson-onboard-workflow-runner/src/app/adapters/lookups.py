"""The three lookups of step S02, External data augmentation: LexisNexis, HIBCC and NPI.

Each asks its system about the customer and says what it found. The answer is raised as
``adapters.lookup.responded`` with the outcome as the status (``found`` or ``not_found``; a failure
to reach the system is not an answer, it is an ``AdapterError`` and the executor retries), and
recorded in the lookup's own field (``lexisnexis_result``, ``hibcc_result``, ``npi_result``),
always with a ``found`` flag, so a customer the system does not know is still a result the step
can be done with.

What each system really accepts and returns is not known yet (the design gives the inputs and the
sources, not the contract). The inputs are the ones the snapshot's action maps: the legal name and
the address for LexisNexis and HIBCC, the NPI for the registry. Comparing the answer with what
Sales entered (``lookup_mismatch``) is not here.
"""

from __future__ import annotations

from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict, Field

from app.adapters.base import (
    AdapterContext,
    AdapterOperation,
    AdapterResult,
    HinRequestClient,
    HumanOption,
    HumanTask,
    LookupClient,
)

# TODO(adapter): every lookup here runs against the SIMULATED client (adapters/simulated.py). None
# of them has been written against the real system. For each, the real implementation needs:
#   - the real contract: endpoint, authentication, request fields, response fields, errors;
#   - a real client (HTTP) registered in place of the simulation, with credentials from the
#     environment or a secret store, never from the repository;
#   - the timeout and retry behaviour (config.adapter_operation.default_timeout, idempotent);
#   - the answer mapped to a stable shape, so the result field holds what the rules read.


class NameAndAddress(BaseModel):
    model_config = ConfigDict(extra="forbid")

    legal_name: str = Field(min_length=1)
    address: dict[str, Any]


class NpiNumber(BaseModel):
    model_config = ConfigDict(extra="forbid")

    npi: str = Field(min_length=1)


def _plain(value: Any) -> str:
    """A text as a person would compare it: no case, no repeated or surrounding spaces."""
    return " ".join(str(value).split()).casefold()


def _differences(entered: dict[str, Any], answer: dict[str, Any]) -> list[str]:
    """The fields (``legal_name``, ``address``) the system's answer gives and that differ from what
    Sales entered. A field the answer does not give is not compared, and an address is compared on
    the parts both give. Only the names of the fields come back, never their values (ADR-0005)."""
    differing: list[str] = []
    name = answer.get("legal_name")
    ours_name = entered.get("legal_name")
    if name is not None and ours_name is not None and _plain(name) != _plain(ours_name):
        differing.append("legal_name")
    theirs, ours = answer.get("address"), entered.get("address")
    if isinstance(theirs, dict) and isinstance(ours, dict):
        shared = theirs.keys() & ours.keys()
        if any(_plain(theirs[k]) != _plain(ours[k]) for k in shared):
            differing.append("address")
    return differing


class _Lookup(AdapterOperation):
    response_event = "adapters.lookup.responded"
    timed = True
    system: ClassVar[str]
    label: ClassVar[str]  # the system as a person says it
    # numbers the person must type to say "found" (the HIN HIBCC holds)
    ask_on_found: ClassVar[tuple[str, ...]] = ()
    client: LookupClient

    def human_task(self, ctx: AdapterContext) -> HumanTask | None:
        """TODO(adapter): HARD-CODED human task, in place of the system (see ``HumanTask``). The
        person says whether the system knows the customer; the answer is recorded in the lookup's
        result field, as the simulated answer would have been."""
        assert self.result_field is not None
        found = {"found": True, "simulated": True, "system": self.system, "answered_by": "a person"}
        return HumanTask(
            title=f"{self.label} lookup: does it know this customer?",
            context={
                k.replace("_", " ").capitalize(): v for k, v in self.inputs.model_dump().items()
            },
            options=(
                HumanOption(
                    "found",
                    "Found",
                    {self.result_field: found},
                    self.fixed_on_found(),
                    self.ask_on_found,
                    ask_data=self.result_field,
                ),
                HumanOption("not_found", "Not found", {self.result_field: {"found": False}}),
                HumanOption(
                    "error",
                    "Unexpected error",
                    {self.result_field.replace("_result", "_failed"): True},
                ),
            ),
        )

    def fixed_on_found(self) -> dict[str, str]:
        """Numbers a "found" answer confirms by itself (no typing). None for most systems."""
        return {}

    async def call(self, ctx: AdapterContext) -> AdapterResult:
        answer = await self.client.lookup(
            self.system, self.inputs.model_dump(), tenant_code=ctx.tenant_code
        )
        if answer is None:
            return AdapterResult("not_found", {"found": False})
        # ``data``: what the system returned, in one place (the fields stay beside it, as before)
        data: dict[str, Any] = {"found": True, **answer, "data": dict(answer)}
        if differing := _differences(self.inputs.model_dump(), answer):
            data["mismatch"] = differing
        return AdapterResult("found", data, self.identifiers_of(answer))

    def identifiers_of(self, answer: dict[str, Any]) -> dict[str, str]:
        """The numbers of the customer in the answer. None for most systems."""
        return {}


class LexisNexisLookup(_Lookup):
    """TODO(adapter): not implemented against LexisNexis (see the note above), and the answer is
    not compared with what Sales entered: a difference should raise ``lookup_mismatch``."""

    key = "lexisnexis.lookup"
    system = "lexisnexis"
    label = "LexisNexis"
    inputs_model = NameAndAddress
    result_field = "lexisnexis_result"


class HibccLookup(_Lookup):
    """Is the customer known to HIBCC, and does it have a HIN (Health Industry Number)?

    TODO(adapter): SIMULATED only. Still to do for the real HIBCC lookup:

    - the real HIBCC contract and client (see the note above); what HIBCC accepts is not known:
      legal name and address are a guess;
    - (done) a HIN in the answer is recorded for the customer, as a ``tenant_id`` identifier;
    - compare the answer with what Sales entered and raise ``lookup_mismatch`` on a difference;
    - a way for Sales or the customer to give a HIN they already have: there is no data field
      for it, so an existing HIN HIBCC does not return can never be used;
    - decide what ``not_found`` and ``error`` do to the onboarding. Today ``not_found`` is a
      recorded result that finishes S02, and a failed call is only retried.
    """

    key = "hibcc.lookup"
    system = "hibcc"
    label = "HIBCC"
    ask_on_found = ("hin",)  # a customer HIBCC knows has a HIN: the person types it
    inputs_model = NameAndAddress
    result_field = "hibcc_result"

    def identifiers_of(self, answer: dict[str, Any]) -> dict[str, str]:
        # a found customer that has a HIN: the HIN is the customer's number, recorded for the tenant
        hin = answer.get("hin")
        return {"hin": str(hin)} if hin else {}


class NpiLookup(_Lookup):
    """TODO(adapter): not implemented against the NPI registry (see the note above). Also: the
    registry holds the provider's name and address, so the answer should be compared with what Sales
    entered (``lookup_mismatch``)."""

    key = "npi.lookup"
    system = "npi"
    label = "NPI registry"
    inputs_model = NpiNumber
    result_field = "npi_result"

    def identifiers_of(self, answer: dict[str, Any]) -> dict[str, str]:
        # the registry knows this NPI: the customer's number is now confirmed by the issuer, so
        # the ``npi`` identifier (recorded unverified with E01) becomes verified
        assert isinstance(self.inputs, NpiNumber)
        return {"npi": self.inputs.npi}

    def fixed_on_found(self) -> dict[str, str]:
        return self.identifiers_of({})


class HibccRequestHin(AdapterOperation):
    """Ask HIBCC to issue a HIN for a customer it has no HIN for (step S09).

    The request is not answered with a HIN: HIBCC issues it later (two to three weeks), on its side,
    and tells us with the event ``hibcc.hin.issued``. So this operation raises no event of its own
    (``response_event`` is None); the step waits for HIBCC's.

    TODO(adapter): SIMULATED only. Also to do: record the request id HIBCC gives as an external
    reference of the onboarding, so that ``hibcc.hin.issued`` (which carries the request id, not our
    onboarding) finds it; a request already made for different details is raised to the specialist;
    what happens when HIBCC refuses, and a reminder when it takes too long (the 21-day setting).
    """

    key = "hibcc.request_hin"
    inputs_model = NameAndAddress
    client: HinRequestClient

    async def call(self, ctx: AdapterContext) -> AdapterResult:
        accepted = await self.client.request_hin(
            self.inputs.model_dump(), tenant_code=ctx.tenant_code
        )
        return AdapterResult("found", accepted)
