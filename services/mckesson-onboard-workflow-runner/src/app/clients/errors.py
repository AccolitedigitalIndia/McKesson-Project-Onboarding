"""What a failed call to another service means to the runner."""

from __future__ import annotations

import httpx

from app.errors import ApiError


class ServiceUnavailable(Exception):
    """The service did not answer usefully: a 5xx, a timeout, no connection. Retry later.

    At intake it becomes a 503 (the sender and the Kafka ingest retry); in an S01 operation it is
    a 503 ``service_unavailable`` outage: the outbox defers the row without counting an attempt.
    """

    def __init__(self, service: str, reason: str, *, misconfigured: bool = False) -> None:
        super().__init__(f"{service} unavailable: {reason}")
        self.service = service
        self.reason = reason
        # our side is wrong (401, 403, or a 404 with no error code: token, permission or URL), not
        # the network: still retried, but not a connection failure (``executor.outbox``)
        self.misconfigured = misconfigured

    def to_api_error(self) -> ApiError:
        return ApiError(503, "service_unavailable", f"{self.service} is not available")


def to_api_error(response: httpx.Response) -> ApiError:
    """A 4xx of the service as the runner's own error: the same status and code, so a sender sees
    the refusal it caused (409 ``tenant_code_taken``, 422 ``unknown_customer_type``...).

    Only the service's code and message are taken (never the request body)."""
    try:
        body = response.json()
    except ValueError:
        body = None
    if isinstance(body, dict):
        inner = body.get("error")
        error: dict[str, object] = inner if isinstance(inner, dict) else body
        code, message = error.get("code"), error.get("message")
        if isinstance(code, str) and isinstance(message, str):
            return ApiError(response.status_code, code, message)
    return ApiError(response.status_code, "service_refused", "The service refused the request")
