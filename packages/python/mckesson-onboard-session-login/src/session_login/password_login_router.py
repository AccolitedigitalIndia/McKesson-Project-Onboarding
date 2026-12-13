"""The dev/QA-only email + password routes (see `password_login`): `POST /auth/password/login`
signs in, `POST /auth/password/status` says whether an address is a user here, has chosen a
password (and gives
the two questions to ask if not), `POST /auth/password/set-password` lets a user without a password
choose one by giving their date of birth and the answers to their two security questions.

Mounted only when `password_login.enabled()` is true, so everywhere else the URL does not exist. It
answers like the Okta callback does once a sign-in succeeds: a session cookie, set the same way.
Every refusal the browser can see is the same 401 with a support reference; the reason is only in
the log. The one exception is a staff member with no role yet: after a correct password they are
told the role is being set up (403 `role_pending`), as the Okta sign-in sends them to that page.
"""

from __future__ import annotations

from auth_core.session_login import REFUSED_NO_ROLE, LoginRefused
from auth_core.session_login.cookies import set_session_cookie
from auth_core.session_login.deps import BackendDep, SettingsDep, require_same_origin
from auth_core.session_login.reference import new_reference
from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import JSONResponse
from mckesson_db.constants import UserType
from mckesson_logging import get_logger
from pydantic import BaseModel, Field

from session_login.backend import SessionCoreBackend
from session_login.password_login import PASSWORD_LOGIN_PATHS, enabled
from session_login.passwords import MAX_PASSWORD_LENGTH, PasswordRefused
from session_login.rate_limit import limit

log = get_logger(__name__)

__all__ = [
    "PASSWORD_LOGIN_PATHS",
    "PasswordLoginRequest",
    "ChoosePasswordRequest",
    "PasswordStatusRequest",
    "password_login_router",
]


class PasswordLoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    # Upper bound only; the rules for a provisioned password are applied when it is set.
    password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH, repr=False)


class PasswordStatusRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)


class ChoosePasswordRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    dob: str = Field(min_length=1, max_length=32)
    answer_1: str = Field(min_length=1, max_length=400, repr=False)
    answer_2: str = Field(min_length=1, max_length=400, repr=False)
    password: str = Field(min_length=1, max_length=MAX_PASSWORD_LENGTH, repr=False)


def password_login_router(*, only_user_type: str) -> APIRouter | None:
    """The router, or None when the password sign-in is off here.

    `only_user_type` is the kind of user this BFF signs in (`external` for the customer app,
    `internal` for the staff app): the other kind is refused like any wrong password. Raises
    `PasswordLoginNotAllowed` when the flag is on in an environment that is not dev or qa."""
    if not enabled():
        return None
    log.warning(
        "password_login_enabled",
        reason="PASSWORD_LOGIN is on (dev and qa only)",
        user_type=only_user_type,
    )
    router = APIRouter(prefix="/auth/password", tags=["auth"])

    @router.post(
        "/login",
        status_code=204,
        dependencies=[Depends(require_same_origin), Depends(limit("login"))],
    )
    async def password_login(
        body: PasswordLoginRequest, settings: SettingsDep, backend: BackendDep
    ) -> Response:
        if not isinstance(backend, SessionCoreBackend):
            # The in-process backend (local development) has no passwords: nothing to answer.
            raise HTTPException(status_code=404, detail="Not found")
        try:
            session_id = await backend.login_with_password(
                body.email, body.password, only_user_type=only_user_type
            )
        except LoginRefused as e:
            if str(e) == REFUSED_NO_ROLE and only_user_type == UserType.INTERNAL.value:
                return JSONResponse(status_code=403, content={"detail": "role_pending"})
            reference = new_reference()
            log.warning("password_login_failed", reference=reference)
            return JSONResponse(
                status_code=401,
                content={"detail": "Invalid email or password", "reference": reference},
            )
        response = Response(status_code=204)
        set_session_cookie(response, settings, session_id, max_age=backend.cookie_max_age())
        return response

    @router.post("/status", dependencies=[Depends(require_same_origin), Depends(limit("status"))])
    async def password_status(body: PasswordStatusRequest, backend: BackendDep) -> JSONResponse:
        if not isinstance(backend, SessionCoreBackend):
            raise HTTPException(status_code=404, detail="Not found")
        status = await backend.password_status(body.email, only_user_type=only_user_type)
        return JSONResponse(
            {
                "exists": status.exists,
                "password_set": status.password_set,
                "questions": list(status.questions) if status.questions else None,
            }
        )

    @router.post(
        "/set-password",
        status_code=204,
        dependencies=[Depends(require_same_origin), Depends(limit("set-password"))],
    )
    async def choose_password(body: ChoosePasswordRequest, backend: BackendDep) -> Response:
        if not isinstance(backend, SessionCoreBackend):
            raise HTTPException(status_code=404, detail="Not found")
        try:
            await backend.choose_password(
                body.email,
                only_user_type=only_user_type,
                dob=body.dob,
                answer_1=body.answer_1,
                answer_2=body.answer_2,
                password=body.password,
            )
        except PasswordRefused as e:
            # The rules say nothing about anyone's account, so this one is told apart.
            return JSONResponse(
                status_code=422, content={"detail": "password_rules", "message": str(e)}
            )
        except LoginRefused:
            reference = new_reference()
            log.warning("password_setup_failed", reference=reference)
            return JSONResponse(
                status_code=401,
                content={"detail": "The details do not match", "reference": reference},
            )
        return Response(status_code=204)

    return router
