"""Shared request dependencies: the database session and the signed-in staff member."""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Annotated

from app.authz_wiring import LOOKUP_TIMEOUT_SECONDS, STAFF_ROW_STATE, StaffRow
from app.cases.acting import set_acting
from app.db.engine import get_sessionmaker, is_db_enabled
from app.mock import users as mock_staff
from app.view_state import ViewStore, read_view_role
from authz_core import Caller, get_caller
from fastapi import Depends, HTTPException, Request
from mckesson_db.access import (
    StaffAccess,
    TenantInfo,
    TenantScope,
    load_staff_access,
    load_staff_tenants,
    tenant_scope,
)
from mckesson_db.constants import PROVIDER_SOLUTIONS_TENANT_CODE, PROVIDER_SOLUTIONS_TENANT_UID
from mckesson_logging import get_logger
from session_login.wiring import route_of, run_lookup
from sqlalchemy.ext.asyncio import AsyncSession

log = get_logger(__name__)


async def get_session() -> AsyncIterator[AsyncSession]:
    if not is_db_enabled():
        raise HTTPException(status_code=503, detail="DATABASE_URL is not configured")
    async with get_sessionmaker()() as session:
        yield session


DbSession = Annotated[AsyncSession, Depends(get_session)]


async def _session_unless_mock(
    caller: Annotated[Caller, Depends(get_caller)],
) -> AsyncIterator[AsyncSession | None]:
    """The database session, except for a local mock staff member (``app.mock.users``), whose
    roles are in memory: they need no database."""
    if mock_staff.by_uid(caller.user_uid) is not None:
        yield None
        return
    async for session in get_session():
        yield session


MOCK_STAFF_TENANT = TenantInfo(
    uid=PROVIDER_SOLUTIONS_TENANT_UID,
    code=PROVIDER_SOLUTIONS_TENANT_CODE,
    name="Provider Solutions",
)


@dataclass(frozen=True)
class StaffContext:
    """The signed-in staff member and what the portal lets them do (read fresh on every request,
    so a role an admin removes stops working at once)."""

    user_uid: uuid.UUID
    email: str
    name: str
    groups: tuple[str, ...]
    permissions: tuple[str, ...]
    # The active internal tenants the person belongs to (Provider Solutions, SES, ...).
    tenants: tuple[TenantInfo, ...] = ()
    # The role whose dashboard the person works in, as they last chose it (None: no choice). Only a
    # selector among the roles they hold; ``queue_roles`` ignores one they no longer hold.
    view_role: str | None = None

    def has(self, permission: str) -> bool:
        return permission in self.permissions

    @property
    def tenant_uids(self) -> frozenset[uuid.UUID]:
        return frozenset(t.uid for t in self.tenants)

    @property
    def scope(self) -> TenantScope:
        """Which tenants' data the person may see (``mckesson_db.access.tenant_scope``: the one
        rule, shared with the services). No tenants means nothing."""
        return tenant_scope(self.tenant_uids)

    @property
    def is_super(self) -> bool:
        """A member of the super tenant sees the data of every tenant. Viewing only: what the
        person may do still comes from ``groups`` and ``permissions``."""
        return self.scope.everything


async def current_staff(
    request: Request,
    caller: Annotated[Caller, Depends(get_caller)],
    db: Annotated[AsyncSession | None, Depends(_session_unless_mock)],
) -> StaffContext:
    """Who is calling and what they may do: a read of their existing row and their roles, never a
    write. The interceptor has already verified the person (an active, pre-provisioned internal
    user); the portal's own tables (assigned by an admin) say what they may do. Okta groups are
    not used. A staff member with no role gets empty ``groups`` and ``permissions``."""
    row = getattr(request.state, STAFF_ROW_STATE, None)
    if caller.user_uid is None or not isinstance(row, StaffRow) or row.user_uid != caller.user_uid:
        # Never: the interceptor sets both. Fail closed rather than guess who this is.
        log.error("staff_context_missing")
        raise HTTPException(status_code=401, detail="Not authenticated")
    user_uid = caller.user_uid
    mock = mock_staff.by_uid(user_uid)
    if mock is not None:
        return StaffContext(
            user_uid=user_uid,
            email=row.email,
            name=row.display_name,
            groups=mock.roles,
            permissions=tuple(sorted(mock_staff.permission_codes(mock))),
            # The mock staff work in Provider Solutions, the tenant that owns the cases of
            # phase 1 and holds new staff (ADR-0008). Without a tenant they would see nothing.
            tenants=(MOCK_STAFF_TENANT,),
            view_role=await read_view_role(None, user_uid, None),
        )
    if db is None:  # never: only a mock staff member has no database session
        raise HTTPException(status_code=503, detail="DATABASE_URL is not configured")
    path, method = route_of(request)

    # Like every permission read, bounded and fail-closed: a store failure is a 503, never a 500
    # and never an allow.
    async def read_access() -> tuple[tuple[TenantInfo, ...], StaffAccess, str | None]:
        # A staff member's roles are added together over every internal tenant they belong to.
        tenants = await load_staff_tenants(db, user_uid)
        access = await load_staff_access(db, user_uid, [t.uid for t in tenants])
        return tenants, access, await read_view_role(db, user_uid, caller.session_uid)

    tenants, access, view_role = await run_lookup(
        read_access,
        timeout=LOOKUP_TIMEOUT_SECONDS,
        error_event="staff_access_lookup_failed",
        reason="staff_access_lookup_failed",
        route=path,
        method=method,
    )
    # Who is acting, for a case source that asks the workflow runner for this person (it reads tasks
    # and answers them as them: app.cases.acting). Set in the request's own context.
    set_acting(user_uid, frozenset(t.uid for t in tenants))
    return StaffContext(
        user_uid=caller.user_uid,
        email=row.email,
        name=row.display_name,
        groups=access.groups,
        permissions=access.permissions,
        tenants=tenants,
        view_role=view_role,
    )


async def view_store(
    caller: Annotated[Caller, Depends(get_caller)],
    db: Annotated[AsyncSession | None, Depends(_session_unless_mock)],
) -> ViewStore:
    """Where the person's choice of dashboard role is saved: their session row (memory for a mock
    staff member, who has none)."""
    return ViewStore(db, caller)


Staff = Annotated[StaffContext, Depends(current_staff)]
