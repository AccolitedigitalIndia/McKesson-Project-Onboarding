"""The shared interceptor (authz-core) for the staff BFF: who is calling, and what they may do
(MPL-351, D5).

``build_interceptor()`` returns the one ``authz_core.Interceptor`` of the app. Every route declares
``@public``, ``@authenticated``, ``@requires`` or ``@requires_any`` (from ``authz_core``); the
permission codes are read from the database on every call, in every environment and session mode.

**Who is calling** (``StaffCallerResolver``) is ``session_login``'s ``SessionCookieResolver``: the
staff session cookie, one ``backend.authenticate`` per request. On top of it:

* a caller the session does not name a user row for (the in-memory login, local only)
  is matched to its existing internal ``onboard.user`` row by the email
  (``session_login.identity_rows``, the same rules as the customer BFF). **No row is a 403 and a
  row is never created**: staff are pre-provisioned by an administrator (D5);
* the row must be an active **internal** user. A customer (or a disabled or unknown row) never
  gets through, whatever session they hold: every refusal writes one ``access_denied`` line;
* the row's email and name are read here, for this request only, and left on ``request.state`` for
  ``/me/access`` and ``/api/access`` (``STAFF_ROW_STATE``): no second lookup of the person.

``Caller.tenant_uids`` is empty on this BFF: the staff member's tenants are read from the database
per request (``app.deps.current_staff``, ADR-0008), and their roles are added together over them.
Logging follows ADR-0005: ids and a reason, never the email, a token or a cookie.
"""

from __future__ import annotations

import dataclasses
import uuid
from dataclasses import dataclass

from app.db.engine import get_sessionmaker
from app.mock import users as mock_staff
from auth_core.session_login import require_same_origin
from authz_core import Caller, Interceptor
from fastapi import HTTPException, Request
from mckesson_db.constants import UserStatus, UserType
from mckesson_logging import AccessDenied, bind_user_context, get_logger
from session_login import identity_rows
from session_login.resolvers import SessionCookieResolver
from session_login.wiring import AppPermissionSource as _AppPermissionSource
from session_login.wiring import CookieSeen, route_of, run_lookup, session_state
from sqlalchemy import text

log = get_logger(__name__)

COOKIE_NAME = "bff_internal_session"
LOOKUP_TIMEOUT_SECONDS = 3.0
STAFF_ROW_STATE = "staff_row"

_STAFF_ROW = text(
    """
    SELECT u.user_type, u.status, u.email, u.display_name
      FROM onboard."user" u
     WHERE u.uid = :uid
    """
)


@dataclass(frozen=True)
class StaffRow:
    """The signed-in staff member's own row (read for this request, never stored or logged)."""

    user_uid: uuid.UUID
    email: str
    display_name: str


async def user_uids_by_email(email: str, user_type: str, idp_user_id: str = "") -> list[uuid.UUID]:
    """The active rows of this type with this email, on this app's engine (reads only).
    A local mock staff member (``app.mock.users``) is answered from memory, no row."""
    mock = mock_staff.by_email(email) if user_type == UserType.INTERNAL.value else None
    if mock is not None:
        return [mock.uid]
    return await identity_rows.user_uids_by_email(get_sessionmaker(), email, user_type, idp_user_id)


async def staff_row_for(user_uid: uuid.UUID) -> tuple[str, str, str, str] | None:
    """(user_type, status, email, display_name) of this row, or None."""
    mock = mock_staff.by_uid(user_uid)
    if mock is not None:  # a local mock staff member: an active internal "row" in memory
        return (UserType.INTERNAL.value, UserStatus.ACTIVE.value, mock.email, mock.name)
    async with get_sessionmaker()() as db:  # reads only: closing the session releases it
        row = (await db.execute(_STAFF_ROW, {"uid": user_uid})).first()
    if row is None:
        return None
    return (str(row.user_type), str(row.status), str(row.email or ""), str(row.display_name or ""))


class AppPermissionSource(_AppPermissionSource):
    """The shared ``session_login.wiring.AppPermissionSource`` on this app's engine, taken at each
    call (``DATABASE_URL`` is read when the engine is first created). A local mock staff member's
    codes come from memory (``app.mock.users``)."""

    def __init__(self) -> None:
        super().__init__(get_sessionmaker)

    async def codes_for(self, caller: Caller) -> frozenset[str] | None:
        mock = mock_staff.by_uid(caller.user_uid)
        if mock is not None:
            return mock_staff.permission_codes(mock)
        return await super().codes_for(caller)


class StaffCallerResolver:
    """The ``authz_core.CallerResolver`` of this BFF (see the module docstring)."""

    def __init__(self, *, lookup_timeout: float = LOOKUP_TIMEOUT_SECONDS) -> None:
        if lookup_timeout <= 0:
            raise ValueError("lookup_timeout must be above zero")
        self._lookup_timeout = lookup_timeout

    async def resolve(self, request: Request, *, trusted_only: bool) -> Caller:
        settings, backend, cookie_name = session_state(request, COOKIE_NAME)
        seen = CookieSeen(backend)
        resolver = SessionCookieResolver(cookie_name, seen, lookup_timeout=self._lookup_timeout)
        # Raises 401 (no or dead session), 403 (trusted-service route) or 503, each already logged.
        try:
            caller = await resolver.resolve(request, trusted_only=trusted_only)
        except HTTPException as e:
            if e.status_code == 403 and not isinstance(e, AccessDenied):
                # The resolver has written this refusal's access_denied line: say so, so the
                # access-denied handler adds the envelope but not a second line.
                headers = dict(e.headers) if e.headers else None
                raise AccessDenied(str(e.detail), logged=True, headers=headers) from e
            raise

        context = seen.cookie_context
        if context is None:  # the resolver returned without a session: never let that through
            raise HTTPException(status_code=401, detail="Not authenticated")
        # Every log line of this request, a denial included, says who it was (never an email).
        bind_user_context(request.scope, idp_user_id=context.link_key)
        # Browsers send cookies on their own, so a state-changing request needs the Origin check,
        # on every route that is not public (as the customer BFF does). Before any database read.
        if settings is None:  # never: a cookie is only authenticated when settings exist
            raise HTTPException(status_code=503, detail="Authentication is not configured")
        require_same_origin(request, settings)

        # This BFF serves staff only: whatever the session says, the row decides (below).
        caller = dataclasses.replace(caller, user_type=UserType.INTERNAL.value)
        if caller.user_uid is None:
            # The in-memory login (local only): match by the email, never create.
            path, method = route_of(request)

            async def lookup(email: str, user_type: str, idp_user_id: str) -> list[uuid.UUID]:
                return await user_uids_by_email(email, user_type, idp_user_id)

            caller = await identity_rows.caller_with_user_row(
                caller,
                email=context.email,
                lookup=lookup,
                route=path,
                method=method,
                timeout=self._lookup_timeout,
            )
        await self._require_active_staff(request, caller)
        return caller

    async def _require_active_staff(self, request: Request, caller: Caller) -> None:
        """The caller's row is an active internal user (not a customer, not disabled)."""
        if caller.user_uid is None:  # never: a row was matched above. Fail closed.
            raise HTTPException(status_code=401, detail="Not authenticated")
        user_uid = caller.user_uid
        path, method = route_of(request)
        row = await run_lookup(
            lambda: staff_row_for(user_uid),
            timeout=self._lookup_timeout,
            error_event="staff_lookup_failed",
            reason="staff_lookup_failed",
            route=path,
            method=method,
        )

        reason: str | None = None
        if row is None or row[0] != UserType.INTERNAL:
            reason = "not_staff"
        elif row[1] != UserStatus.ACTIVE:
            reason = "user_disabled"
        if reason is not None:
            log.info(
                "access_denied",
                category="security",
                outcome="denied",
                reason=reason,
                user_id=str(caller.user_uid),
                route=path,
                method=method,
            )
            raise AccessDenied(logged=True)
        if row is None:  # unreachable: no row was refused above
            raise HTTPException(status_code=401, detail="Not authenticated")
        setattr(
            request.state,
            STAFF_ROW_STATE,
            StaffRow(user_uid=user_uid, email=row[2], display_name=row[3]),
        )


def build_interceptor() -> Interceptor:
    """The app's interceptor. Register it before any route is added (a router copies the app's
    dependencies when a route is added), then call ``authz_core.assert_routes_declared``."""
    return Interceptor(StaffCallerResolver(), AppPermissionSource())


__all__ = [
    "COOKIE_NAME",
    "STAFF_ROW_STATE",
    "AppPermissionSource",
    "StaffCallerResolver",
    "StaffRow",
    "build_interceptor",
    "staff_row_for",
    "user_uids_by_email",
]
