"""What an administrator configured for the customer: the intake steps and the upload rules.

``GET /settings/intake?customerType=``  the steps (questions and documents) the intake wizard shows
``GET /settings/document-upload``       the largest file and the allowed types of an upload

The customer's browser reads these and follows them (the wizard builds its steps from the first, the
upload zone checks a file against the second *before* sending it). The upload route checks the same
rules again on the server (``routes/documents.py``), because a browser check can be bypassed.

An administrator saves them through the staff side (the Workflow Runner's configurator, MK2-03-02);
the customer API only reads. See ``app.settings_store`` for what happens with no database.
"""

from __future__ import annotations

from typing import Annotated

from app.auth import CurrentUser
from app.logging import get_logger
from app.settings_store import current_intake_settings, current_upload_rules
from authz_core import requires_any
from fastapi import APIRouter, HTTPException, Query
from pydantic import ValidationError
from shared_api.schemas import (
    ArchetypeEnum,
    DocumentTypeRuleOut,
    DocumentUploadSettingsResponse,
    IntakeSettingsResponse,
)

log = get_logger(__name__)

router = APIRouter()


@router.get(
    "/settings/intake",
    response_model=IntakeSettingsResponse,
    responses={
        404: {"description": "No intake settings are saved for this customer type"},
        422: {"description": "customerType is not one of the customer types"},
        503: {"description": "The settings could not be read"},
    },
)
@requires_any("access.send_invitation", "queue.view_own")
async def get_intake_settings(
    customer_type: Annotated[ArchetypeEnum, Query(alias="customerType")], user: CurrentUser
) -> IntakeSettingsResponse:
    found = await current_intake_settings(customer_type.value)
    if found is None:
        raise HTTPException(
            status_code=404, detail="Intake settings are not configured for this customer type"
        )
    try:
        return IntakeSettingsResponse.model_validate(
            {
                "customer_type": customer_type,
                "version_no": found.version_no,
                "steps": found.steps,
            }
        )
    except ValidationError as exc:
        # Saved settings are checked when they are saved, so this means the stored shape and this
        # contract have drifted apart: say so, with the ids, instead of answering with half of it.
        log.error(
            "intake_settings_unreadable",
            customer_type=customer_type.value,
            version_no=found.version_no,
            error_count=exc.error_count(),
        )
        raise HTTPException(status_code=503, detail="Intake settings are unavailable") from exc


@router.get(
    "/settings/document-upload",
    response_model=DocumentUploadSettingsResponse,
    responses={503: {"description": "The settings could not be read"}},
)
@requires_any("access.send_invitation", "queue.view_own")
async def get_document_upload_settings(user: CurrentUser) -> DocumentUploadSettingsResponse:
    """The rule of each document type that has one (the size and the types allowed for it)."""
    rules = await current_upload_rules()
    return DocumentUploadSettingsResponse(
        document_types=[
            DocumentTypeRuleOut(
                document_type=r.type_key,
                name=r.name,
                version_no=r.version_no,
                max_file_bytes=r.max_file_bytes,
                allowed_content_types=list(r.allowed_content_types),
                allowed_extensions=list(r.allowed_extensions),
            )
            for r in rules
        ]
    )
