"""Client for the user-service, which owns `onboard.user`.

The invitation-service does not touch the database. It records an invited person, and finds an
existing one, by calling the user-service's HTTP API:

* `GET  /users?email=&user_type=external` — is this address already a user, and in what status?
* `POST /users` (status `invited`) — create the external user. The user-service enforces the rules
  (the tenant must be a customer tenant; one external user per email) and answers 422 / 409.
* `POST /users/{uid}/tenants` — give an existing user one more customer tenant (no invitation).
* `POST /users/{uid}/invite` — a contact the onboarding recorded as `pending_approval` is being
  invited for the first time: it becomes `invited`.
* `DELETE /users/{uid}/invitation-bounce` — forget a bounced invitation email (a new one was sent).
* `GET  /ready` — is the user-service (and its database) up? Used by this service's `/health`.

Only status codes and the user-service's `code` field are carried in errors; response bodies hold
emails and are never logged.
"""

from __future__ import annotations

import time
import uuid
from datetime import datetime
from typing import Any

import httpx
from mckesson_logging import correlation_headers, get_logger
from pydantic import BaseModel, ConfigDict

log = get_logger(__name__)


class AddonRecord(BaseModel):
    model_config = ConfigDict(extra="ignore")

    is_primary: bool = False
    # What Okta last said about the person's account: None (no Okta user yet), STAGED (created, no
    # email sent), PROVISIONED (the invitation email went out), ACTIVE.
    okta_status: str | None = None
    # Set when Okta reported the last invitation email as bounced (MPL-348); cleared on a new send.
    invitation_bounced_at: datetime | None = None


class UserRecord(BaseModel):
    """The fields of a user-service `UserOut` this service needs."""

    model_config = ConfigDict(extra="ignore")

    uid: uuid.UUID
    email: str
    tenant_uids: list[uuid.UUID]
    status: str
    created_at: datetime
    addon_info: AddonRecord | None = None

    @property
    def is_primary(self) -> bool:
        return self.addon_info.is_primary if self.addon_info else False

    @property
    def has_bounced_invitation(self) -> bool:
        return self.addon_info is not None and self.addon_info.invitation_bounced_at is not None


class UserServiceError(Exception):
    """The user-service could not be reached, or answered an unexpected error."""

    def __init__(self, message: str, *, status_code: int | None = None, code: str | None = None):
        super().__init__(message)
        self.status_code = status_code
        self.code = code


class InvalidTenantError(UserServiceError):
    """The tenant does not exist, or is not a customer (external) tenant."""


class UserExistsError(UserServiceError):
    """An external user with this email already exists."""


class AlreadyMemberError(UserServiceError):
    """The user already belongs to that tenant."""


class UserServiceClient:
    def __init__(self, http: httpx.AsyncClient) -> None:
        self._http = http

    @classmethod
    def from_config(
        cls,
        *,
        base_url: str,
        timeout_seconds: float = 5.0,
        transport: httpx.AsyncBaseTransport | None = None,
        service_token: str | None = None,
    ) -> UserServiceClient:
        # The user-service answers only callers holding a service key (X-Service-Token); this
        # service's own key opens only the routes it calls.
        headers = {"x-service-token": service_token} if service_token else {}
        return cls(
            httpx.AsyncClient(
                base_url=base_url, timeout=timeout_seconds, transport=transport, headers=headers
            )
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _send(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        # Logged: method, path (never the query string or body: they hold the email), status and
        # duration. The path is a fixed route, so it carries no PII.
        started = time.perf_counter()
        # The caller's correlation ID goes on, so the user-service logs this request under it.
        kwargs["headers"] = {**correlation_headers(), **kwargs.get("headers", {})}
        try:
            response = await self._http.request(method, url, **kwargs)
        except httpx.HTTPError as exc:
            # Class name only: httpx messages can include the request URL (which has the email).
            log.warning(
                "user_service_call_failed",
                method=method,
                path=url,
                error=type(exc).__name__,
                duration_ms=round((time.perf_counter() - started) * 1000, 1),
            )
            raise UserServiceError(f"User service unreachable ({type(exc).__name__})") from exc
        log.info(
            "user_service_call_completed",
            method=method,
            path=url,
            status_code=response.status_code,
            duration_ms=round((time.perf_counter() - started) * 1000, 1),
        )
        return response

    @staticmethod
    def _code(response: httpx.Response) -> str | None:
        try:
            body = response.json()
        except ValueError:
            return None
        code = body.get("code") if isinstance(body, dict) else None
        return code if isinstance(code, str) else None

    async def find_external_by_email(self, email: str) -> UserRecord | None:
        response = await self._send(
            "GET", "/users", params={"email": email, "user_type": "external", "limit": 1}
        )
        if response.status_code != 200:
            raise UserServiceError(
                f"User service returned HTTP {response.status_code}",
                status_code=response.status_code,
                code=self._code(response),
            )
        items = response.json().get("items", [])
        return UserRecord.model_validate(items[0]) if items else None

    async def create_invited(
        self,
        *,
        email: str,
        display_name: str,
        tenant_uid: uuid.UUID | None = None,
        tenant_code: str | None = None,
        is_primary: bool = False,
    ) -> UserRecord:
        """Create an external user with status `invited`, on a tenant given by uid or by code."""
        tenant = (
            {"tenant_uid": str(tenant_uid)}
            if tenant_uid is not None
            else {"tenant_code": tenant_code}
        )
        response = await self._send(
            "POST",
            "/users",
            json={
                "user_type": "external",
                **tenant,
                "is_primary": is_primary,
                "email": email,
                "display_name": display_name,
                "status": "invited",
            },
        )
        if response.status_code == 201:
            return UserRecord.model_validate(response.json())
        code = self._code(response)
        if response.status_code == 422 and code in ("tenant_mismatch", "tenant_not_found"):
            raise InvalidTenantError("tenant is not a customer tenant", status_code=422, code=code)
        if response.status_code == 409 and code == "email_conflict":
            raise UserExistsError("user already exists", status_code=409, code=code)
        raise UserServiceError(
            f"User service returned HTTP {response.status_code}",
            status_code=response.status_code,
            code=code,
        )

    async def add_tenant(
        self,
        user_uid: uuid.UUID,
        *,
        tenant_uid: uuid.UUID | None = None,
        tenant_code: str | None = None,
    ) -> UserRecord:
        """Give an existing user one more tenant, named by uid or by code. Returns the user.

        A code no tenant has yet creates the customer tenant; a uid cannot create one.
        """
        tenant: dict[str, Any] = (
            {"tenant_uid": str(tenant_uid)}
            if tenant_uid is not None
            else {"tenant_code": tenant_code, "create_tenant": True}
        )
        response = await self._send("POST", f"/users/{user_uid}/tenants", json=tenant)
        if response.status_code == 200:
            return UserRecord.model_validate(response.json())
        code = self._code(response)
        if response.status_code == 422 and code in ("tenant_mismatch", "tenant_not_found"):
            raise InvalidTenantError("tenant is not a customer tenant", status_code=422, code=code)
        if response.status_code == 409 and code == "already_member":
            raise AlreadyMemberError("already a member", status_code=409, code=code)
        raise UserServiceError(
            f"User service returned HTTP {response.status_code}",
            status_code=response.status_code,
            code=code,
        )

    async def mark_invited(self, user_uid: uuid.UUID) -> UserRecord:
        """Move a `pending_approval` user to `invited` (idempotent: an invited one stays so).

        Raises `UserServiceError` (code `not_pending_approval`, 409) for an active or disabled user.
        """
        response = await self._send("POST", f"/users/{user_uid}/invite")
        if response.status_code == 200:
            return UserRecord.model_validate(response.json())
        raise UserServiceError(
            f"User service returned HTTP {response.status_code}",
            status_code=response.status_code,
            code=self._code(response),
        )

    async def record_okta_details(
        self,
        user_uid: uuid.UUID,
        *,
        okta_user_id: str | None = None,
        okta_status: str | None = None,
        okta_created_at: datetime | None = None,
    ) -> None:
        """Store what Okta reported on the user's `user_addon_info` (only the fields given)."""
        body: dict[str, str] = {}
        if okta_user_id is not None:
            body["okta_user_id"] = okta_user_id
        if okta_status is not None:
            body["okta_status"] = okta_status
        if okta_created_at is not None:
            body["okta_created_at"] = okta_created_at.isoformat()
        response = await self._send("PATCH", f"/users/{user_uid}/okta", json=body)
        if response.status_code != 200:
            raise UserServiceError(
                f"User service returned HTTP {response.status_code}",
                status_code=response.status_code,
                code=self._code(response),
            )

    async def clear_invitation_bounce(self, user_uid: uuid.UUID) -> None:
        """Forget the bounce recorded on the user: a new invitation email has gone out."""
        response = await self._send("DELETE", f"/users/{user_uid}/invitation-bounce")
        if response.status_code != 204:
            raise UserServiceError(
                f"User service returned HTTP {response.status_code}",
                status_code=response.status_code,
                code=self._code(response),
            )

    async def is_ready(self) -> bool:
        try:
            response = await self._http.get("/ready")
        except httpx.HTTPError:
            return False
        return response.status_code == 200
