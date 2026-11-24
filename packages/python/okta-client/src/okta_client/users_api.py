"""Client for the Okta Users API: create, look up and activate users.

Okta has no "send this address an email" call; the invitation email is a side
effect of activating a user with `sendEmail=true`. The email text itself
("Welcome aboard", ...) is the *User Activation* template in Okta Admin
(Customizations -> Emails), not something this client renders.

Only the calls the invitation flow needs are implemented. The activation response carries
an `activationToken`/`activationUrl`; it is deliberately discarded so it can
never reach a log line or an API response.
"""

from __future__ import annotations

import time
from typing import Any
from urllib.parse import quote

import httpx

from okta_client.exchange_archive import ExchangeSink, record_exchange
from okta_client.response_log import OktaResponseLog


class OktaError(Exception):
    """Okta answered with an error (or could not be reached)."""

    def __init__(self, message: str, *, status_code: int | None = None, code: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.code = code  # Okta errorCode, e.g. E0000001


class OktaUserExistsError(OktaError):
    """A user with this login already exists in Okta."""


class OktaUsersApiClient:
    def __init__(
        self,
        http: httpx.AsyncClient,
        response_log: OktaResponseLog | None = None,
        exchange_sink: ExchangeSink | None = None,
    ):
        self._http = http
        self._response_log = response_log or OktaResponseLog()
        self._exchange_sink = exchange_sink

    @classmethod
    def from_config(
        cls,
        *,
        org_url: str,
        api_token: str,
        timeout_seconds: float = 10.0,
        response_log_file: str | None = None,
        exchange_sink: ExchangeSink | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> OktaUsersApiClient:
        """Build a client for one Okta org. `api_token` is an SSWS token and is never logged.

        `exchange_sink`, when given, receives a masked copy of every request and response.
        """
        http = httpx.AsyncClient(
            base_url=org_url,
            headers={
                "Authorization": f"SSWS {api_token}",
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
            timeout=timeout_seconds,
            transport=transport,
        )
        return cls(http, OktaResponseLog(response_log_file), exchange_sink)

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _request(self, method: str, url: str, **kwargs: Any) -> dict[str, Any]:
        request = self._http.build_request(method, url, **kwargs)
        started = time.perf_counter()
        try:
            response = await self._http.send(request)
        except httpx.HTTPError as exc:
            # Class name only: httpx messages can include the request URL.
            self._response_log.record(
                method=method,
                path=url,
                status_code=None,
                duration_ms=(time.perf_counter() - started) * 1000,
                failure=type(exc).__name__,
            )
            record_exchange(
                self._exchange_sink,
                request,
                None,
                duration_ms=(time.perf_counter() - started) * 1000,
                failure=type(exc).__name__,
            )
            raise OktaError(f"Okta unreachable ({type(exc).__name__})") from exc
        duration_ms = (time.perf_counter() - started) * 1000
        record_exchange(self._exchange_sink, request, response, duration_ms=duration_ms)
        if response.is_success:
            self._response_log.record(
                method=method, path=url, status_code=response.status_code, duration_ms=duration_ms
            )
            body = response.json() if response.content else {}
            return body if isinstance(body, dict) else {}
        try:
            err = response.json()
        except ValueError:
            err = {}
        code = err.get("errorCode") if isinstance(err, dict) else None
        summary = err.get("errorSummary", "") if isinstance(err, dict) else ""
        cause_list = (
            [str(c.get("errorSummary", "")) for c in (err.get("errorCauses") or [])]
            if isinstance(err, dict)
            else []
        )
        causes = " ".join(cause_list)
        self._response_log.record(
            method=method,
            path=url,
            status_code=response.status_code,
            duration_ms=duration_ms,
            okta_error_code=code,
            okta_error_summary=summary,
            okta_error_causes=cause_list,
        )
        if response.status_code == 400 and "already exists" in f"{summary} {causes}".lower():
            raise OktaUserExistsError("user already exists", status_code=400, code=code)
        raise OktaError(
            f"Okta returned HTTP {response.status_code}",
            status_code=response.status_code,
            code=code,
        )

    async def create_staged_user(self, *, email: str, first_name: str, last_name: str) -> str:
        """POST /api/v1/users?activate=false -> the new user's id (status STAGED)."""
        body = await self._request(
            "POST",
            "/api/v1/users",
            params={"activate": "false"},
            json={
                "profile": {
                    "login": email,
                    "email": email,
                    "firstName": first_name,
                    "lastName": last_name,
                }
            },
        )
        return str(body["id"])

    async def get_user(self, login: str) -> dict[str, Any]:
        """GET /api/v1/users/{login} -> {"id": ..., "status": ...}."""
        body = await self._request("GET", f"/api/v1/users/{quote(login, safe='')}")
        return {"id": str(body["id"]), "status": str(body.get("status", ""))}

    async def activate_and_send_email(self, user_id: str) -> None:
        """POST /api/v1/users/{id}/lifecycle/activate?sendEmail=true."""
        await self._request(
            "POST",
            f"/api/v1/users/{quote(user_id, safe='')}/lifecycle/activate",
            params={"sendEmail": "true"},
        )

    async def resend_activation(self, user_id: str) -> None:
        """POST /users/{id}/lifecycle/reactivate?sendEmail=true (user already PROVISIONED)."""
        await self._request(
            "POST",
            f"/api/v1/users/{quote(user_id, safe='')}/lifecycle/reactivate",
            params={"sendEmail": "true"},
        )
