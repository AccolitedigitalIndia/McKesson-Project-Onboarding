"""LOCAL DEV ONLY: stands in for "Okta workforce org -> McKesson identity provider".

With SIGNIN_GATEWAY=mock, GET /auth/login?login_hint=<email> signs in a test
staff identity from mock_staff.json (plus an optional, git-ignored
mock_staff.local.json) as if McKesson's identity provider had authenticated
them, then lands on the staff app. Unknown emails get the 1.10 failure screen.
No Okta or identity-provider call is made. Refused outside local/development
(load_mock_settings already refuses to start there).

The mock identity proves WHO signed in only. What they may do is read from the database on every
call, as in production: the interceptor matches the email to an existing, pre-provisioned internal
`onboard.user` row (never created; no row is a 403) and the roles an administrator gave that row
decide the rest. So a mock staff member needs a row (see README.md).

Real staff sign-in is the Okta redirect in auth_core (login_hint is forwarded
so Okta's IdP routing rules can send staff straight to McKesson's sign-in).
"""

from __future__ import annotations

import json
import secrets
from pathlib import Path
from typing import Any

from auth_core.oidc import is_development_env
from auth_core.session_login import Session, new_reference, set_session_cookie
from auth_core.session_login.deps import SettingsDep, StoreDep
from auth_core.session_login.sessions import now
from fastapi import APIRouter, HTTPException
from fastapi.responses import RedirectResponse
from onboard_logging import get_logger

_DIR = Path(__file__).parent
_FIXTURE = _DIR / "mock_staff.json"
_LOCAL_FIXTURE = _DIR / "mock_staff.local.json"

log = get_logger(__name__)


def load_mock_staff(
    fixture: Path = _FIXTURE, local_fixture: Path | None = _LOCAL_FIXTURE
) -> dict[str, dict[str, Any]]:
    entries = list(json.loads(fixture.read_text(encoding="utf-8"))["users"])
    if local_fixture is not None and local_fixture.is_file():
        entries += json.loads(local_fixture.read_text(encoding="utf-8")).get("users", [])
    return {str(u["email"]).lower(): u for u in entries}


def build_mock_federation_router(customer_signin_url: str) -> APIRouter:
    router = APIRouter(prefix="/auth", tags=["auth"])

    @router.get("/login")
    async def mock_login(
        settings: SettingsDep, store: StoreDep, login_hint: str | None = None
    ) -> RedirectResponse:
        if not settings.is_mock or not is_development_env():
            raise HTTPException(status_code=404, detail="Not Found")
        if not login_hint:
            # The shared email screen (0.1) lives in the customer app.
            return RedirectResponse(customer_signin_url, status_code=302)

        user = load_mock_staff().get(login_hint.strip().lower())
        if user is None:
            reference = new_reference()
            # The reference is what the user quotes to support; never the email.
            log.warning("login_failed", reason="unknown_mock_staff", reference=reference)
            sep = "&" if "?" in settings.failure_url else "?"
            return RedirectResponse(f"{settings.failure_url}{sep}ref={reference}", status_code=302)

        email = str(user["email"]).lower()
        sub = f"staff-{email.split('@')[0]}"
        t = now()
        session_id = store.create(
            Session(
                sub=sub,
                email=email,
                groups=[],  # roles come from the database, never from the sign-in
                access_token=f"mock-{secrets.token_urlsafe(24)}",
                refresh_token=None,
                access_expires_at=t + settings.session_absolute_seconds,
                created_at=t,
                last_seen_at=t,
                name=str(user.get("name", "")),
            )
        )
        # Same event as the real Okta login (auth_core), with the identity id
        # only (ADR-0005: no email).
        log.info("staff_login", idp_user_id=sub, gateway="mock")
        response = RedirectResponse(settings.post_login_url, status_code=302)
        set_session_cookie(response, settings, session_id)
        return response

    return router
