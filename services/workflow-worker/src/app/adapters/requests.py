"""Two requests that are answered later, by a person or a signature.

They are ``salesforce.request_account_number`` (S04), ``docusign.send_prefilled_form`` (S12) and
``docusign.send_declarations`` (S13).

Neither answers with the thing asked for, so neither raises an event of its own
(``response_event`` is None): the call is accepted and the step waits for the event that brings the
answer. For S04 that is ``salesforce.account.number_returned``, which the master data person
raises when the SAP number is written (the S04 task). For S12 it is the GPO enrollment return
(``command_center.gpo_enrollment.returned``), after the form is signed (E09).

TODO(adapter): SIMULATED only (``SimulatedRequestClient``): nothing is sent to Salesforce or
DocuSign, the request is just accepted. Also to do: the real calls (the Salesforce request that
starts the Master Data Case, the DocuSign envelope made from the prefilled form), the request or
envelope id kept as an external reference of the onboarding so the later event finds it, and what
happens when the system refuses. Neither call is idempotent, so a retry must not send twice.
"""

from __future__ import annotations

from typing import Protocol

from pydantic import BaseModel, ConfigDict

from app.adapters.base import AdapterContext, AdapterOperation, AdapterResult


class NoInputs(BaseModel):
    """These operations take nothing from the action: the system finds what it needs by the id."""

    model_config = ConfigDict(extra="forbid")


class DeclarationInputs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    declaration: str | None = None  # which declaration; left out: all that apply


class RequestClient(Protocol):
    async def submit(self, system: str, operation: str, *, tenant_code: str) -> None: ...


class SimulatedRequestClient:
    """TODO(adapter): a stand-in that accepts every request and sends nothing."""

    async def submit(self, system: str, operation: str, *, tenant_code: str) -> None:
        return None


class RequestAccountNumber(AdapterOperation):
    """Ask Salesforce for the SAP account number (step S04)."""

    key = "salesforce.request_account_number"
    inputs_model = NoInputs
    client: RequestClient

    async def call(self, ctx: AdapterContext) -> AdapterResult:
        await self.client.submit(
            "salesforce", "request_account_number", tenant_code=ctx.tenant_code
        )
        return AdapterResult("found")


class SendPrefilledForm(AdapterOperation):
    """Send the prefilled GPO enrollment form to the customer to sign (step S12)."""

    key = "docusign.send_prefilled_form"
    inputs_model = NoInputs
    client: RequestClient

    async def call(self, ctx: AdapterContext) -> AdapterResult:
        await self.client.submit("docusign", "send_prefilled_form", tenant_code=ctx.tenant_code)
        return AdapterResult("found")


class SendDeclarations(AdapterOperation):
    """Send the manufacturer declaration forms to be signed (step S13)."""

    key = "docusign.send_declarations"
    inputs_model = DeclarationInputs
    client: RequestClient

    async def call(self, ctx: AdapterContext) -> AdapterResult:
        await self.client.submit("docusign", "send_declarations", tenant_code=ctx.tenant_code)
        return AdapterResult("found")
