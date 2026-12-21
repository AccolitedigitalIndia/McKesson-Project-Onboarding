"""Who the customer is: the tenant and its contact are made through the user-service.

The runner does not write ``onboard.*``. The user-service owns the tenant, the user, the
``user_addon_info`` row and the membership (ADR-0008), and the runner calls its HTTP API:

* ``POST /tenants`` is the customer tenant of a case (repeat-safe: a second call finds it);
* ``GET /users?email=&user_type=external`` finds the contact, ``POST /users`` makes it,
  ``POST /users/{uid}/tenants`` gives an existing person one more tenant;
* ``GET /users?tenant_uid=&user_type=external&limit=1`` says whether a tenant has a contact;
* ``GET /tenants?uids=`` gives the name and code of the tenants of a case (one call for many);
* ``GET /role-members?role=&tenant_uids=`` says who holds a role (whom a person may pick for a
  task, who may do a team's work);
* ``GET /users/{uid}/staff-check?tenant_uid=`` says whether a person may own a case of the tenant;
* ``GET /users/{uid}/access`` gives the permission codes of a signed-in staff member, asked on
  every call (never cached: a role an administrator removes stops working at once).

The runner reads no ``onboard.*`` table at all: a test fails if any of its SQL names one.

These calls are not part of the runner's database transaction: the user-service commits each one
at once, so an event whose runner transaction rolls back leaves a tenant or a user behind. The
calls themselves are repeat-safe (a second call finds what the first made), and the actions that
use them recognise their own earlier leftovers (``runtime/actions/tenant.py``: a tenant with no case
is the orphan of this event's earlier try), so an event that fails half-way and comes again carries
on. A call that has been made is never undone.

A refusal of the data itself (a tenant code a customer cannot have) is a 4xx ``ApiError``, as it
was when the runner wrote the tables. A user-service that cannot be reached, or answers 5xx or does
not accept the runner's key, is ``IdentityUnavailable`` (503): the event is not lost, the sender
sends it again (a failed adapter action is retried).

Only ids, status codes and the user-service's ``code`` are logged: never an email or a name.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

import httpx
from mckesson_logging import correlation_headers, get_logger

from app.errors import TRANSIENT_STATUSES, ApiError

log = get_logger(__name__)


class IdentityUnavailable(ApiError):
    """The user-service could not do it now (unreachable, 5xx, or it refuses the runner's key).

    ``transient`` is true for an outage (unreachable, timeout, 502/503/504): see ``is_outage``. A
    refused key, an unknown status or another 5xx is not transient: it counts as an attempt."""

    def __init__(self, reason: str, *, transient: bool = True) -> None:
        super().__init__(
            503, "identity_unavailable", f"The user service is not available: {reason}"
        )
        self.transient = transient


class UserExists(Exception):
    """An external user with this email exists already (a call made it first)."""


@dataclass(frozen=True)
class TenantInfo:
    """A tenant, as far as the runner shows it."""

    uid: uuid.UUID
    code: str
    name: str


@dataclass(frozen=True)
class RoleMember:
    """A user who holds a role: the id and the display name, never an email."""

    user_uid: uuid.UUID
    display_name: str


@dataclass(frozen=True)
class Contact:
    """A user of the user-service, as far as the runner needs it."""

    uid: uuid.UUID
    tenant_uids: tuple[uuid.UUID, ...]
    status: str = "active"  # ``disabled``: the person is left alone (CLAUDE.md)


@dataclass(frozen=True)
class Membership:
    """Which customers a contact belongs to and whether they are the primary contact."""

    user_uid: uuid.UUID
    status: str
    is_primary: bool
    tenant_uids: tuple[uuid.UUID, ...]


@dataclass(frozen=True)
class BouncedContact:
    """A contact whose invitation bounce is on record and not cleared: ids and times only."""

    user_uid: uuid.UUID
    okta_event_id: str
    bounced_at: datetime
    is_primary: bool
    tenant_uids: tuple[uuid.UUID, ...]


@dataclass(frozen=True)
class PrimaryContact:
    """The primary external user of a tenant: personal data, never logged."""

    email: str
    status: str
    display_name: str


class UserDirectory(Protocol):
    """What the runner asks of the user-service. ``UserServiceClient`` is the HTTP one; the tests
    bring their own (``testing.fake_user_service``)."""

    async def create_tenant(self, code: str, name: str) -> tuple[uuid.UUID, bool]:
        """The customer tenant with this code, and whether this call made it."""
        ...

    async def find_external_user(self, email: str) -> Contact | None:
        """The external user with exactly this email (the user-service lists users only by an exact
        email or a tenant, never "all"), or None."""
        ...

    async def create_external_user(
        self,
        tenant_uid: uuid.UUID,
        email: str,
        display_name: str,
        is_primary: bool,
        status: str,
    ) -> uuid.UUID:
        """Make the user in the tenant. Raises ``UserExists`` when the email is taken."""
        ...

    async def add_user_to_tenant(self, user_uid: uuid.UUID, tenant_uid: uuid.UUID) -> None:
        """One more tenant for an existing user; already a member is fine."""
        ...

    async def tenant_has_external_user(self, tenant_uid: uuid.UUID) -> bool: ...

    async def primary_contact(self, tenant_uid: uuid.UUID) -> PrimaryContact | None:
        """The tenant's primary external user (the first made, when there are several), or None."""
        ...

    async def display_names(self, uids: Iterable[uuid.UUID]) -> dict[uuid.UUID, str]:
        """The display name of each user (staff or contact) found; an unknown uid is left out."""
        ...

    async def membership(self, user_uid: uuid.UUID) -> Membership | None:
        """A customer contact's tenants and primary flag, or None (unknown, or not a contact)."""
        ...

    async def bounced_contacts(
        self, limit: int, after: tuple[datetime, uuid.UUID] | None = None
    ) -> list[BouncedContact]:
        """The contacts whose invitation bounce is on record and not cleared, oldest bounce first.
        ``after`` is the (bounced at, user) of the last one of the page before."""
        ...

    async def tenants(self, uids: Iterable[uuid.UUID]) -> dict[uuid.UUID, TenantInfo]:
        """The tenants with these uids, by uid. A uid no tenant has is not in the answer."""
        ...

    async def tenants_named(self, name: str) -> list[TenantInfo]:
        """The customer tenants with this name (case and surrounding spaces ignored)."""
        ...

    async def role_members(
        self, role: str, tenant_uids: Iterable[uuid.UUID] | None
    ) -> list[RoleMember]:
        """The active users who hold the role, by name. With ``tenant_uids`` only those who belong
        to one of them (an empty collection: nobody)."""
        ...

    async def is_staff_of_tenant(self, user_uid: uuid.UUID, tenant_uid: uuid.UUID) -> bool:
        """Active internal staff with a role who belongs to the tenant."""
        ...

    async def permission_codes(self, user_uid: uuid.UUID) -> frozenset[str]:
        """What the staff member may do now. Empty for a person the service does not know."""
        ...

    async def roles(self, user_uid: uuid.UUID) -> frozenset[str]:
        """The active roles the staff member holds (added together over every internal tenant they
        belong to). Empty for a person the service does not know."""
        ...


class UserServiceClient:
    """The HTTP client of the user-service."""

    def __init__(self, http: httpx.AsyncClient) -> None:
        self._http = http

    @classmethod
    def from_config(
        cls,
        *,
        base_url: str,
        service_token: str,
        timeout_seconds: float = 5.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> UserServiceClient:
        # The user-service answers only a caller that holds a key (X-Service-Token), and the key
        # says who is calling: this one opens only the routes the runner needs.
        return cls(
            httpx.AsyncClient(
                base_url=base_url,
                timeout=timeout_seconds,
                transport=transport,
                headers={"x-service-token": service_token},
            )
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _send(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        # Logged: the route (a fixed path), the status and the time. Never the query or the body.
        started = time.perf_counter()
        kwargs["headers"] = {**correlation_headers(), **kwargs.get("headers", {})}
        try:
            response = await self._http.request(method, path, **kwargs)
        except httpx.HTTPError as exc:
            log.warning(
                "user_service_call_failed",
                method=method,
                path=_route(path),
                error=type(exc).__name__,  # the class only: httpx messages can carry the URL
                duration_ms=round((time.perf_counter() - started) * 1000, 1),
            )
            raise IdentityUnavailable(f"unreachable ({type(exc).__name__})") from exc
        log.info(
            "user_service_call_completed",
            method=method,
            path=_route(path),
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

    def _unavailable(
        self, response: httpx.Response, *, force_transient: bool = False
    ) -> IdentityUnavailable:
        """A status the runner cannot act on: the service failed (5xx) or refuses the runner's key
        (401, 403), or answered something this client does not know."""
        code = self._code(response)
        try:
            path = _route(response.request.url.path)
        except RuntimeError:  # a response that was not made by a request (only in tests)
            path = None
        log.error(
            "user_service_call_refused",
            method=response.request.method if path else None,
            path=path,
            status_code=response.status_code,
            code=code,
        )
        return IdentityUnavailable(
            f"HTTP {response.status_code}",
            transient=force_transient or response.status_code in TRANSIENT_STATUSES,
        )

    def _refused(self, response: httpx.Response, *, lookup: bool = False) -> ApiError:
        """A 4xx the service gave for THIS request (a client error: never an outage, e.g. 404
        ``not_found`` for a tenant or user the runner may not touch). It is a permanent failure that
        counts as an attempt. A refused key (401, 403) is the runner's own fault and stays
        ``IdentityUnavailable`` (not transient, so it counts as an attempt too). A 408, 425 or 429
        says "later" (``TRANSIENT_STATUSES``): an outage, retried. A ``lookup`` is a GET of a list:
        a 404 there is a route the service does not have (a deploy that is not finished), so it is
        an outage too, never a permanent answer about the data."""
        if (
            response.status_code in (401, 403)
            or response.status_code in TRANSIENT_STATUSES
            or response.status_code < 400
            or response.status_code >= 500
            or (lookup and response.status_code == 404)
        ):
            return self._unavailable(
                response, force_transient=lookup and response.status_code == 404
            )
        return ApiError(
            response.status_code,
            self._code(response) or "user_service_refused",
            "The user service refused the request",
        )

    async def create_tenant(self, code: str, name: str) -> tuple[uuid.UUID, bool]:
        response = await self._send("POST", "/tenants", json={"tenant_code": code, "name": name})
        if response.status_code in (200, 201):
            return uuid.UUID(response.json()["uid"]), response.status_code == 201
        reason = self._code(response)
        if response.status_code == 409 and reason == "tenant_code_taken":
            raise ApiError(
                409, "tenant_code_taken", "This tenant code already belongs to another tenant"
            )
        if response.status_code == 422:
            # The user-service checks a tenant code and a name the way the table does.
            raise ApiError(
                422,
                "tenant_code_rejected",
                "The user service does not accept this tenant: the code takes capital letters, "
                "digits and _, starting with a letter, up to 25 characters; the name 1 to 200",
            )
        raise self._refused(response)

    async def find_external_user(self, email: str) -> Contact | None:
        response = await self._send(
            "GET", "/users", params={"email": email, "user_type": "external", "limit": 1}
        )
        if response.status_code != 200:
            raise self._refused(response, lookup=True)
        items = response.json().get("items", [])
        if not items:
            return None
        return Contact(
            uuid.UUID(items[0]["uid"]),
            tuple(uuid.UUID(t) for t in items[0].get("tenant_uids", [])),
            str(items[0].get("status", "active")),
        )

    async def create_external_user(
        self,
        tenant_uid: uuid.UUID,
        email: str,
        display_name: str,
        is_primary: bool,
        status: str,
    ) -> uuid.UUID:
        response = await self._send(
            "POST",
            "/users",
            json={
                "user_type": "external",
                "tenant_uid": str(tenant_uid),
                "email": email,
                "display_name": display_name,
                "is_primary": is_primary,
                "status": status,
            },
        )
        if response.status_code == 201:
            return uuid.UUID(response.json()["uid"])
        reason = self._code(response)
        if response.status_code == 409 and reason == "email_conflict":
            raise UserExists
        if response.status_code == 422:
            raise ApiError(
                422, "contact_rejected", f"The user service does not accept this contact: {reason}"
            )
        raise self._refused(response)

    async def add_user_to_tenant(self, user_uid: uuid.UUID, tenant_uid: uuid.UUID) -> None:
        response = await self._send(
            "POST", f"/users/{user_uid}/tenants", json={"tenant_uid": str(tenant_uid)}
        )
        if response.status_code == 200:
            return
        reason = self._code(response)
        if response.status_code == 409 and reason == "already_member":
            return  # the same event again: nothing to add
        if response.status_code == 422:
            raise ApiError(
                422, "contact_rejected", f"The user service does not accept this contact: {reason}"
            )
        raise self._refused(response)

    async def tenant_has_external_user(self, tenant_uid: uuid.UUID) -> bool:
        response = await self._send(
            "GET",
            "/users",
            params={"tenant_uid": str(tenant_uid), "user_type": "external", "limit": 1},
        )
        if response.status_code != 200:
            raise self._refused(response, lookup=True)
        return bool(response.json().get("items"))

    async def display_names(self, uids: Iterable[uuid.UUID]) -> dict[uuid.UUID, str]:
        wanted = list(dict.fromkeys(uids))
        found: dict[uuid.UUID, str] = {}
        for start in range(0, len(wanted), BATCH):
            chunk = wanted[start : start + BATCH]
            response = await self._send(
                "GET", "/users/display-names", params={"uids": ",".join(str(u) for u in chunk)}
            )
            if response.status_code != 200:
                raise self._refused(response, lookup=True)
            for item in response.json().get("items", []):
                found[uuid.UUID(item["uid"])] = str(item["display_name"])
        return found

    async def membership(self, user_uid: uuid.UUID) -> Membership | None:
        response = await self._send("GET", f"/users/{user_uid}/membership")
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise self._refused(response, lookup=True)
        body = response.json()
        return Membership(
            uuid.UUID(body["user_uid"]),
            str(body["status"]),
            bool(body["is_primary"]),
            tuple(uuid.UUID(t) for t in body.get("tenant_uids", [])),
        )

    async def bounced_contacts(
        self, limit: int, after: tuple[datetime, uuid.UUID] | None = None
    ) -> list[BouncedContact]:
        params: dict[str, str] = {"limit": str(limit)}
        if after is not None:
            params.update(after_at=after[0].isoformat(), after_uid=str(after[1]))
        response = await self._send("GET", "/users/invitation-bounces", params=params)
        if response.status_code != 200:
            raise self._refused(response, lookup=True)
        return [
            BouncedContact(
                uuid.UUID(i["user_uid"]),
                str(i["okta_event_id"]),
                datetime.fromisoformat(i["bounced_at"]),
                bool(i["is_primary"]),
                tuple(uuid.UUID(t) for t in i.get("tenant_uids", [])),
            )
            for i in response.json().get("items", [])
        ]

    async def primary_contact(self, tenant_uid: uuid.UUID) -> PrimaryContact | None:
        response = await self._send(
            "GET",
            "/users",
            params={"tenant_uid": str(tenant_uid), "user_type": "external", "limit": 100},
        )
        if response.status_code != 200:
            raise self._refused(response, lookup=True)
        primaries = [
            i
            for i in response.json().get("items", [])
            if (i.get("addon_info") or {}).get("is_primary")
        ]
        if not primaries:
            return None
        first = min(primaries, key=lambda i: (str(i["created_at"]), str(i["uid"])))
        return PrimaryContact(
            str(first["email"]), str(first["status"]), str(first.get("display_name") or "")
        )

    async def tenants(self, uids: Iterable[uuid.UUID]) -> dict[uuid.UUID, TenantInfo]:
        wanted = list(dict.fromkeys(uids))
        found: dict[uuid.UUID, TenantInfo] = {}
        for start in range(0, len(wanted), BATCH):
            chunk = wanted[start : start + BATCH]
            response = await self._send(
                "GET", "/tenants", params={"uids": ",".join(str(u) for u in chunk)}
            )
            if response.status_code != 200:
                raise self._unavailable(response)
            for item in response.json().get("items", []):
                uid = uuid.UUID(item["uid"])
                found[uid] = TenantInfo(uid, str(item["tenant_code"]), str(item["name"]))
        return found

    async def tenants_named(self, name: str) -> list[TenantInfo]:
        response = await self._send("GET", "/tenants/by-name", params={"name": name.strip()})
        if response.status_code != 200:
            raise self._unavailable(response)
        return [
            TenantInfo(uuid.UUID(i["uid"]), str(i["tenant_code"]), str(i["name"]))
            for i in response.json().get("items", [])
        ]

    async def role_members(
        self, role: str, tenant_uids: Iterable[uuid.UUID] | None
    ) -> list[RoleMember]:
        if tenant_uids is None:
            return await self._members(role, None)
        wanted = sorted(set(tenant_uids))
        if not wanted:
            return []
        found: dict[uuid.UUID, RoleMember] = {}
        for start in range(0, len(wanted), BATCH):
            for member in await self._members(role, wanted[start : start + BATCH]):
                found[member.user_uid] = member
        return sorted(found.values(), key=lambda m: (m.display_name, m.user_uid))

    async def _members(self, role: str, tenant_uids: list[uuid.UUID] | None) -> list[RoleMember]:
        params: dict[str, str] = {"role": role}
        if tenant_uids is not None:
            params["tenant_uids"] = ",".join(str(u) for u in tenant_uids)
        response = await self._send("GET", "/role-members", params=params)
        if response.status_code == 422 and self._code(response) == "tenant_uids_required":
            # an external role is listed for named tenants only (the user-service's rule)
            raise ApiError(
                422,
                "tenant_required_for_external_role",
                "This role belongs to customer contacts: name the tenant (tenant_uid)",
            )
        if response.status_code != 200:
            raise self._refused(response)
        return [
            RoleMember(uuid.UUID(i["user_uid"]), str(i["display_name"]))
            for i in response.json().get("items", [])
        ]

    async def is_staff_of_tenant(self, user_uid: uuid.UUID, tenant_uid: uuid.UUID) -> bool:
        response = await self._send(
            "GET", f"/users/{user_uid}/staff-check", params={"tenant_uid": str(tenant_uid)}
        )
        if response.status_code != 200:
            raise self._unavailable(response)
        return bool(response.json().get("eligible"))

    async def _access(self, user_uid: uuid.UUID) -> dict[str, Any]:
        response = await self._send("GET", f"/users/{user_uid}/access")
        if response.status_code == 404:
            return {}  # a person the service does not know holds nothing
        if response.status_code != 200:
            raise self._unavailable(response)  # never an allow: the caller answers 503
        body = response.json()
        return body if isinstance(body, dict) else {}

    async def permission_codes(self, user_uid: uuid.UUID) -> frozenset[str]:
        return frozenset(
            str(code) for code in (await self._access(user_uid)).get("permissions", [])
        )

    async def roles(self, user_uid: uuid.UUID) -> frozenset[str]:
        return frozenset(str(group) for group in (await self._access(user_uid)).get("groups", []))


# The most ids one call to the user-service carries. A uuid is 37 characters in the query string:
# 100 of them are about 3.7 KB (200 came to 7.4 KB, near the 8 KB a server accepts by default).
BATCH = 100


def _route(path: str) -> str:
    """The route without the ids in it (``/users/<uid>/tenants``), for the log."""
    parts = path.split("/")
    return "/".join("{uid}" if _is_uuid(p) else p for p in parts)


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


# ---------------------------------------------------------------- the directory the runner uses
_directory: UserDirectory | None = None


def use(directory: UserDirectory | None) -> None:
    """Set the directory every ``IntakeRepository`` without its own uses (None: none)."""
    global _directory
    _directory = directory


def current() -> UserDirectory:
    if _directory is None:
        raise IdentityUnavailable("the runner has no USER_SERVICE_URL")
    return _directory
