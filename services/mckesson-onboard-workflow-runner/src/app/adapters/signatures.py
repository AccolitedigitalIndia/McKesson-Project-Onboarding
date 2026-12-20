"""The signature check: ``docusign.check_signature``.

Asks DocuSign whether the signature on a document the customer marked as signed is valid. The
answer is raised as ``docusign.signature.checked`` with the outcome as the status (``passed`` or
``failed``) and the document type as data. The event's actions record the signed mark for a passed
check, and close the customer's signing task once every document is signed and passed.

TODO(adapter): an ``error`` answer (only the human task below offers it; the simulated client never
gives it) is not recorded as a check result: the event is refused (422 ``invalid_status``) and the
document and the signing task stay as they were. The real client must map DocuSign's own failures to
a retry, or to a task for the team lead.

TODO(adapter): SIMULATED only (``SimulatedSignatureClient``): a document type that contains
``invalid`` fails, any other passes. The real DocuSign call (envelope status and the signer's
certificate, by the envelope id kept as an external reference) is still to do.
"""

from __future__ import annotations

from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.adapters.base import (
    AdapterContext,
    AdapterOperation,
    AdapterResult,
    HumanOption,
    HumanTask,
)

CHECK_EVENT = "docusign.signature.checked"


class SignatureToCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_type: str = Field(min_length=1)


class SignatureClient(Protocol):
    async def check(self, document_type: str) -> bool: ...


class SimulatedSignatureClient:
    """TODO(adapter): a stand-in for DocuSign (see the module note)."""

    async def check(self, document_type: str) -> bool:
        return "invalid" not in document_type.lower()


class SignatureCheck(AdapterOperation):
    key = "docusign.check_signature"
    inputs_model = SignatureToCheck
    response_event = CHECK_EVENT
    inputs: SignatureToCheck
    client: SignatureClient

    async def call(self, ctx: AdapterContext) -> AdapterResult:
        ok = await self.client.check(self.inputs.document_type)
        return AdapterResult("passed" if ok else "failed")

    def human_task(self, ctx: AdapterContext) -> HumanTask:
        """TODO(adapter): HARD-CODED human task, in place of DocuSign (see ``HumanTask``)."""
        return HumanTask(
            title="DocuSign check: is the signature on this document valid?",
            context={"Document type": self.inputs.document_type},
            options=(
                HumanOption("passed", "Valid signature"),
                HumanOption("failed", "Invalid signature"),
                HumanOption("error", "Unexpected error"),
            ),
        )

    def event_data(self) -> dict[str, str]:
        return {"document_type": self.inputs.document_type}
