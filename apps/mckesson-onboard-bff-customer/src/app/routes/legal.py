"""GET /legal/{slug}: a legal document's text for the portal's legal pages.

Author: Mehzabeen Malik

Public (the pages are reachable before sign-in). The text comes from the
configured content source via `app.legal`; see that package for how to point
a document at another source.
"""

from __future__ import annotations

from app.legal import LegalContentUnavailable, get_legal_document
from authz_core import public
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from mckesson_logging import CONTENT_UNAVAILABLE, error_envelope
from shared_api.schemas import ErrorEnvelope, LegalDocument, LegalDocumentSlugEnum

router = APIRouter()


@router.get(
    "/legal/{slug}",
    response_model=LegalDocument,
    responses={404: {"description": "No such document"}, 503: {"model": ErrorEnvelope}},
)
@public
async def legal_document(
    slug: str, request: Request, response: Response
) -> LegalDocument | JSONResponse:
    try:
        document_slug = LegalDocumentSlugEnum(slug)
    except ValueError:
        raise HTTPException(status_code=404, detail="Not Found") from None
    try:
        document = await get_legal_document(document_slug)
    except LegalContentUnavailable:
        reference = getattr(request.state, "request_id", "")
        return JSONResponse(error_envelope(reference, CONTENT_UNAVAILABLE), status_code=503)
    # Browsers and CDNs may keep it briefly; the BFF caches the source for longer.
    response.headers["Cache-Control"] = "public, max-age=300"
    return document
