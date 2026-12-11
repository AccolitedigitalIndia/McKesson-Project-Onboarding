"""The document check: ``document_ai.validate_document``.

Asks the document checker whether an uploaded document is the right one and complete. The answer
is raised as ``document_ai.document.checked`` with the outcome as the status (``passed`` or
``failed``) and the document type as data, which the event's ``record_document`` action writes to
the current version. A failure creates a task for a person to review it.

TODO(adapter): SIMULATED only (``SimulatedDocumentClient``): a file whose name contains ``bad``,
``fail`` or ``blurry`` fails, any other passes. The real Document AI contract, a client, and the
file itself (it is not stored yet, see ``repository/documents.py``) are still to do.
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

CHECK_EVENT = "document_ai.document.checked"


class DocumentToCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_type: str = Field(min_length=1)
    version: int = Field(default=1, ge=1)
    file_name: str = ""


class DocumentCheckClient(Protocol):
    async def check(self, document_type: str, file_name: str) -> bool: ...


class SimulatedDocumentClient:
    """TODO(adapter): a stand-in for the document checker (see the module note)."""

    FAILS = ("bad", "fail", "blurry")

    async def check(self, document_type: str, file_name: str) -> bool:
        return not any(word in file_name.lower() for word in self.FAILS)


class DocumentCheck(AdapterOperation):
    key = "document_ai.validate_document"
    inputs_model = DocumentToCheck
    response_event = CHECK_EVENT
    inputs: DocumentToCheck
    client: DocumentCheckClient

    async def call(self, ctx: AdapterContext) -> AdapterResult:
        ok = await self.client.check(self.inputs.document_type, self.inputs.file_name)
        return AdapterResult("passed" if ok else "failed")

    def human_task(self, ctx: AdapterContext) -> HumanTask:
        """TODO(adapter): HARD-CODED human task, in place of the document checker (see
        ``HumanTask``). The person says whether the document is the right one and complete."""
        return HumanTask(
            title="Document check: is this the right, complete document?",
            context={
                "Document type": self.inputs.document_type,
                "File name": self.inputs.file_name,
                "Version": self.inputs.version,
            },
            options=(
                HumanOption("passed", "Passed"),
                HumanOption("failed", "Failed"),
                HumanOption("error", "Unexpected error"),
            ),
        )

    def event_data(self) -> dict[str, str]:
        return {"document_type": self.inputs.document_type}
