"""Requests that are answered later, by a person or a signature.

They are ``salesforce.request_account_number`` (S04), ``salesforce.complete_account`` (S15),
``docusign.send_prefilled_form`` (S12) and ``docusign.send_declarations`` (S13).

**The PS shell account process (MVP, release 1).** Master data (MDM) creates an account in two
requests. S04 asks for a *shell account*, with credit and pricing left empty, as soon as the
onboarding is launched; the SAP account number comes back. S15 sends the *finished request* when
credit, pricing, the HIN and the values are in, and MDM completes the account (S16 unblocks it).
Each request is also a task for MDM, which stands for MDM's work item. A child
site makes its own two requests (its own S04 and S15). A fix for the shell account process exists
but is not deployed for release 1, so release 2 will change both requests.

TODO(mdm): both requests are mocks. The real ones create the Master Data Case in Salesforce (or
the message for the MDM queue), keep its id as an external reference of the account, and read the
answer. What each request carries and how the answer comes back is not settled.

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


class CompleteAccount(AdapterOperation):
    """Send the finished request: MDM completes the shell account (step S15).

    TODO(mdm): MOCK, see the module docstring. The real request carries the account number, the
    credit result, the approved pricing, the HIN and the validated values. It is sent once, when
    S15 starts, and MDM's answer is the account being unblocked (E17).
    """

    key = "salesforce.complete_account"
    inputs_model = NoInputs
    client: RequestClient

    async def call(self, ctx: AdapterContext) -> AdapterResult:
        await self.client.submit("salesforce", "complete_account", tenant_code=ctx.tenant_code)
        return AdapterResult("found")


class UnlockAccount(AdapterOperation):
    """Lift the ordering block of the account through Salesforce, SAP updated (Step 6).

    TODO(mdm): MOCK, like the requests above: nothing is sent. The answer is E17
    (``salesforce.account.unblocked``), which records the decision ``master_data_unblock``.
    """

    key = "salesforce.unlock_account"
    inputs_model = NoInputs
    client: RequestClient

    async def call(self, ctx: AdapterContext) -> AdapterResult:
        await self.client.submit("salesforce", "unlock_account", tenant_code=ctx.tenant_code)
        return AdapterResult("found")


class SendTechnologySetup(AdapterOperation):
    """Send the setup information of each service in scope to the Technology team (Step S47).

    TODO(adapter): MOCK, like the requests above: nothing is sent. Flow v2.3 (answer to Open Item
    Q8): Technology works outside OnBoard, so there is no task; the answer is the event
    ``adapters.technology.sent``, which ends the step. What the message carries and where it goes
    (a queue, an email, a ticket) is not decided.
    """

    key = "technology.send_setup_info"
    inputs_model = NoInputs
    response_event = "adapters.technology.sent"
    client: RequestClient

    async def call(self, ctx: AdapterContext) -> AdapterResult:
        await self.client.submit("technology", "send_setup_info", tenant_code=ctx.tenant_code)
        return AdapterResult("sent")


class SendCustomerSuccessSetup(AdapterOperation):
    """Send the customer's setup and training information to Customer Success (Step S48).

    TODO(adapter): MOCK, see ``SendTechnologySetup``.
    The answer is ``adapters.customer_success.sent``.
    """

    key = "customer_success.send_setup_info"
    inputs_model = NoInputs
    response_event = "adapters.customer_success.sent"
    client: RequestClient

    async def call(self, ctx: AdapterContext) -> AdapterResult:
        await self.client.submit("customer_success", "send_setup_info", tenant_code=ctx.tenant_code)
        return AdapterResult("sent")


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
