"""LOCAL ONLY: stands in for "Okta workforce org -> McKesson identity provider" (see `app.mock`).

With SIGNIN_GATEWAY=mock, GET /auth/login?login_hint=<email> signs in a mock staff member from
`app.mock.users` as if McKesson's identity provider had authenticated them, then lands on the staff
app. It mirrors the real staff sign-in: staff with no role get no session and go to the "role being
set up" page, and an unknown email gets the sign-in failure screen with a support reference. No
Okta or identity-provider call is made. Registered before auth-core's /auth/login, so it wins.
"""

from __future__ import annotations

import os
import secrets

from app.db.engine import get_sessionmaker, is_db_enabled
from app.mock import users as mock_staff
from auth_core.oidc import is_development_env
from auth_core.session_login import (
    LoginRefused,
    TokenSet,
    new_reference,
    set_session_cookie,
)
from auth_core.session_login.deps import SettingsDep
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from mckesson_db.constants import UserType
from mckesson_logging import get_logger
from session_login import identity_rows

log = get_logger(__name__)

# The shared email screen (0.1) lives in the customer app.
_DEFAULT_CUSTOMER_SIGNIN_URL = "http://localhost:5173/login"


def _with_ref(url: str, reference: str) -> str:
    return f"{url}{'&' if '?' in url else '?'}ref={reference}"


async def _active_staff_row(email: str) -> bool:
    """LOCAL ONLY: whether exactly one active internal `onboard.user` row has this email, so a
    staff member provisioned in the local database can sign in without a mock entry."""
    if not is_db_enabled():
        return False
    uids = await identity_rows.user_uids_by_email(
        get_sessionmaker(), email, UserType.INTERNAL.value
    )
    return len(uids) == 1


def build_mock_federation_router() -> APIRouter:
    router = APIRouter(prefix="/auth", tags=["auth"])

    @router.get("/login")
    async def mock_login(
        request: Request, settings: SettingsDep, login_hint: str | None = None
    ) -> RedirectResponse:
        if not mock_staff.enabled() or not is_development_env():
            raise HTTPException(status_code=404, detail="Not Found")
        if not login_hint:
            signin = os.getenv("CUSTOMER_SIGNIN_URL") or _DEFAULT_CUSTOMER_SIGNIN_URL
            return RedirectResponse(signin, status_code=302)

        email = login_hint.strip().lower()
        person = mock_staff.identity(email)
        if person is None and await _active_staff_row(email):
            # A staff member from the local database: the session backend reads their roles
            # (and refuses one with none), as it does for a real sign-in.
            sub = f"staff-{email.split('@')[0]}"
            name = email.split("@")[0]
            role_count = -1  # unknown here; the backend reads them from the database
        elif person is None:
            reference = new_reference()
            # The reference is what the user quotes to support; never the email.
            log.warning("login_failed", reason="unknown_mock_staff", reference=reference)
            return RedirectResponse(_with_ref(settings.failure_url, reference), status_code=302)
        elif person.is_staff and not person.roles:
            # As the real staff sign-in: no role, no session (STAFF_PENDING_URL).
            log.info("login_refused", reason="no_role", idp_user_id=person.sub, gateway="mock")
            return RedirectResponse(settings.pending_url, status_code=302)
        else:
            sub, name, email = person.sub, person.name, person.email
            role_count = len(person.roles)

        backend = request.app.state.session_login.backend
        claims: dict[str, object] = {
            "sub": sub,
            "uid": sub,
            "email": email,
            "name": name,
            "groups": [],
        }
        tokens = TokenSet(
            access_token=f"mock-{secrets.token_urlsafe(24)}",
            id_token="",
            refresh_token=None,
            # Long enough that the session's own idle/absolute limits apply first.
            expires_in=28800,
        )
        try:
            session_id = await backend.login(claims, tokens)
        except LoginRefused as e:
            reference = new_reference()
            log.warning("login_failed", reason=str(e), reference=reference, gateway="mock")
            return RedirectResponse(_with_ref(settings.failure_url, reference), status_code=302)
        # Same event as the real Okta login (auth_core), with the identity id only (no email).
        log.info("staff_login", idp_user_id=sub, gateway="mock", role_count=role_count)
        response = RedirectResponse(settings.post_login_url, status_code=302)
        set_session_cookie(response, settings, session_id, max_age=backend.cookie_max_age())
        return response

    return router
