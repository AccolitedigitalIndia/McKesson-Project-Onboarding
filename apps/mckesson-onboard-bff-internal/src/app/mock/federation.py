"""LOCAL ONLY: stands in for "Okta workforce org -> McKesson identity provider" (see `app.mock`).

With SIGNIN_GATEWAY=mock, GET /auth/login?login_hint=<email> signs in a mock staff member from
`app.mock.users` as if McKesson's identity provider had authenticated them, then lands on the staff
app. It mirrors the real staff sign-in: staff with no role, and an unknown email, get no session
and the sign-in failure screen with a support reference. No Okta or identity-provider call is
made. Registered before auth-core's /auth/login, so it wins.
"""

from __future__ import annotations

import os
import secrets

from app.mock import users as mock_staff
from auth_core.oidc import is_development_env
from auth_core.session_login import (
    NO_ROLE_TAG,
    LoginRefused,
    TokenSet,
    new_reference,
    set_session_cookie,
)
from auth_core.session_login.deps import SettingsDep
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from mckesson_logging import get_logger

log = get_logger(__name__)

# The shared email screen (0.1) lives in the customer app.
_DEFAULT_CUSTOMER_SIGNIN_URL = "http://localhost:5173/login"


def _with_ref(url: str, reference: str) -> str:
    return f"{url}{'&' if '?' in url else '?'}ref={reference}"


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

        person = mock_staff.identity(login_hint)
        if person is None:
            reference = new_reference()
            # The reference is what the user quotes to support; never the email.
            log.warning("login_failed", reason="unknown_mock_staff", reference=reference)
            return RedirectResponse(_with_ref(settings.failure_url, reference), status_code=302)
        if person.is_staff and not person.roles:
            # As the real staff sign-in: no role, no session, the failure screen with a reference
            # that carries the same opaque reason code.
            reference = new_reference(NO_ROLE_TAG)
            log.warning(
                "login_failed",
                reason="no_role",
                reference=reference,
                idp_user_id=person.sub,
                gateway="mock",
            )
            return RedirectResponse(_with_ref(settings.failure_url, reference), status_code=302)

        backend = request.app.state.session_login.backend
        claims: dict[str, object] = {
            "sub": person.sub,
            "uid": person.sub,
            "email": person.email,
            "name": person.name,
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
        log.info(
            "staff_login", idp_user_id=person.sub, gateway="mock", role_count=len(person.roles)
        )
        response = RedirectResponse(settings.post_login_url, status_code=302)
        set_session_cookie(response, settings, session_id, max_age=backend.cookie_max_age())
        return response

    return router
