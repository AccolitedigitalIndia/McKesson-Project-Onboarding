"""Minimal Okta Users API client: create a STAGED user, then activate + email.

Okta has no "send this address an email" call; the invitation email is a side
effect of activating a user with `sendEmail=true`. The email text itself
("Welcome aboard", ...) is the *User Activation* template in Okta Admin
(Customizations -> Emails), not something this service renders.

Only the three calls we need are implemented. The activation response carries
an `activationToken`/`activationUrl`; it is deliberately discarded so it can
never reach a log line or an API response.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

import httpx

from app.config import Settings


class OktaError(Exception):
    """Okta answered with an error (or could not be reached)."""

    def __init__(self, message: str, *, status_code: int | None = None, code: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.code = code  # Okta errorCode, e.g. E0000001


class OktaUserExistsError(OktaError):
    """A user with this login already exists in Okta."""


class OktaClient:
    def __init__(self, http: httpx.AsyncClient):
        self._http = http

    @classmethod
    def from_settings(
        cls, settings: Settings, transport: httpx.AsyncBaseTransport | None = None
    ) -> OktaClient:
        http = httpx.AsyncClient(
            base_url=settings.okta_org_url,
            headers={
                "Authorization": f"SSWS {settings.okta_api_token.get_secret_value()}",
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
            timeout=settings.okta_timeout_seconds,
            transport=transport,
        )
        return cls(http)

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _request(self, method: str, url: str, **kwargs: Any) -> dict[str, Any]:
        try:
            response = await self._http.request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            # Class name only: httpx messages can include the request URL.
            raise OktaError(f"Okta unreachable ({type(exc).__name__})") from exc
        if response.is_success:
            body = response.json() if response.content else {}
            return body if isinstance(body, dict) else {}
        try:
            err = response.json()
        except ValueError:
            err = {}
        code = err.get("errorCode") if isinstance(err, dict) else None
        summary = err.get("errorSummary", "") if isinstance(err, dict) else ""
        causes = (
            " ".join(str(c.get("errorSummary", "")) for c in (err.get("errorCauses") or []))
            if isinstance(err, dict)
            else ""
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
