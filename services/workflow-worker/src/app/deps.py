"""Who may call: the shared service token, and which tenants' data the call may reach.

The worker is internal: only a BFF holding the service token can reach it. The BFF has already
signed the person in and works out, from the database and on every request, which tenants they
belong to (ADR-0008); it sends them in ``X-Tenant-Scope``. The worker trusts that header the way it
trusts the token, and applies the one rule, ``mckesson_db.access.tenant_scope``: a member of the
super tenant sees every case, anyone else the cases their tenants own, and no tenants (or no header)
means nothing.
"""

from __future__ import annotations

import hmac
import uuid
from typing import Annotated

from fastapi import Header, Request
from mckesson_db.access import TenantScope, tenant_scope

from app.errors import ApiError

SCOPE_HEADER = "X-Tenant-Scope"


def parse_scope(raw: str) -> TenantScope:
    """``"<uuid>,<uuid>"`` to a scope. An empty value is an empty scope (nothing). 400 when a part
    is not a uuid: the message never echoes it."""
    try:
        tenants = [uuid.UUID(part.strip()) for part in raw.split(",") if part.strip()]
    except ValueError:
        raise ApiError(400, "bad_tenant_scope", f"{SCOPE_HEADER} must list tenant ids") from None
    return tenant_scope(tenants)


async def required_scope(
    x_tenant_scope: Annotated[str | None, Header()] = None,
) -> TenantScope:
    """The scope of a call made for a person. Without the header it is EMPTY: a caller that forgets
    it gets nothing, never everything."""
    return parse_scope(x_tenant_scope) if x_tenant_scope is not None else tenant_scope([])


async def optional_scope(
    x_tenant_scope: Annotated[str | None, Header()] = None,
) -> TenantScope | None:
    """For the event door, which system callers (Salesforce, Okta) use with no person behind them:
    ``None`` is a system call, not scoped. A BFF that forwards a person's event sends the header."""
    return parse_scope(x_tenant_scope) if x_tenant_scope is not None else None


def require_service_token(
    request: Request, x_service_token: Annotated[str | None, Header()] = None
) -> None:
    """Only a trusted caller (a BFF or an adapter) may send events: it sends the shared secret in
    ``X-Service-Token``. The comparison is constant-time. Not applied to /health and /ready."""
    expected: str | None = request.app.state.service_token
    if expected is None:
        if request.app.state.allow_unauthenticated:  # Settings built by hand in a test
            return
        raise ApiError(401, "unauthorized", "The service has no service token configured")
    if x_service_token is None or not hmac.compare_digest(
        x_service_token.encode(), expected.encode()
    ):
        raise ApiError(401, "unauthorized", "A valid service token is required")
