"""Standard error envelope for unhandled errors (ADR-0005, AC2).

Shape (mirrored by `ErrorEnvelope` in mckesson-onboard-shared-api and `ErrorEnvelopeSchema` in
api-types)::

    {"error": {"code": "internal_error", "message": "<text>", "reference": "<request_id>"}}

Messages are fixed per code. Never put exception text, stack traces, SQL or paths in them.
"""

from __future__ import annotations

from typing import Any

INTERNAL_ERROR = "internal_error"
ACCESS_DENIED = "access_denied"
# A page whose content comes from another system (e.g. the legal pages) could not get it.
CONTENT_UNAVAILABLE = "content_unavailable"

ERROR_MESSAGES: dict[str, str] = {
    INTERNAL_ERROR: (
        "Something went wrong on our side. Please try again, or contact support and "
        "quote the reference."
    ),
    ACCESS_DENIED: (
        "You don't have access to this. If you think you should, contact support and "
        "quote the reference."
    ),
    CONTENT_UNAVAILABLE: (
        "This content isn't available right now. Please try again later, or contact support "
        "and quote the reference."
    ),
}


def error_envelope(reference: str, code: str = INTERNAL_ERROR) -> dict[str, Any]:
    return {
        "error": {
            "code": code,
            "message": ERROR_MESSAGES.get(code, ERROR_MESSAGES[INTERNAL_ERROR]),
            "reference": reference,
        }
    }
