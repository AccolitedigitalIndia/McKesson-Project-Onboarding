"""Standard error envelope for unhandled errors (ADR-0005, AC2).

Shape (mirrored by `ErrorEnvelope` in lasso-schemas and `ErrorEnvelopeSchema` in api-types)::

    {"error": {"code": "internal_error", "message": "<text>", "reference": "<request_id>"}}

Messages are fixed per code. Never put exception text, stack traces, SQL or paths in them.
"""

from __future__ import annotations

from typing import Any

INTERNAL_ERROR = "internal_error"

ERROR_MESSAGES: dict[str, str] = {
    INTERNAL_ERROR: (
        "Something went wrong on our side. Please try again, or contact support and "
        "quote the reference."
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
