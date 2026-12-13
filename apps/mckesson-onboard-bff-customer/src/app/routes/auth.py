from __future__ import annotations

import os
from typing import Any

from app.auth import bearer_scheme, is_development_env, resolve_auth_context
from app.limiter import limiter
from auth_core.routing import Audience, route_for_email, staff_domains_from_env
from authz_core import public
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, EmailStr

router = APIRouter()

API_PATHS_AUTH_LOGIN = "/auth/login"


class SignInRouteRequest(BaseModel):
    email: EmailStr


class SignInRouteResponse(BaseModel):
    audience: Audience
    # Where the browser goes to start that audience's Okta login. Relative for
    # customers (same origin as the sign-in page); absolute for staff, since the
    # staff session cookie belongs to the staff app's own origin.
    login_url: str


class WhoAmIResponse(BaseModel):
    user_id: str
    email: str
    org_id: str
    groups: list[str]


_WHOAMI_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {
        "content": {
            "application/json": {
                "examples": {
                    "mock_user": {
                        "summary": "Dev mock user resolved from a mock JWT",
                        "value": {
                            "userId": "user-dr.patel",
                            "email": "dr.patel@patelretina.example",
                            "orgId": "org-mock-001",
                            "groups": ["onboarding:user"],
                        },
                    }
                }
            }
        }
    },
    404: {"description": "Not in a development environment"},
}


@router.get(
    "/auth/whoami",
    response_model=WhoAmIResponse,
    responses=_WHOAMI_RESPONSES,
    # Surface the bearer scheme in OpenAPI (lock icon, security requirement)
    # without taking auth as a parameter. bearer_scheme runs at request time
    # but is non-enforcing (auto_error=False returns None on missing header
    # instead of raising) — actual auth still happens via get_auth_context
    # inside the body, AFTER the dev-env gate. Do not strip the env gate
    # below: this dep does not enforce auth.
    dependencies=[Depends(bearer_scheme)],
)
@public
async def whoami(request: Request) -> WhoAmIResponse:
    # Dev-only diagnostic endpoint. Env gate runs BEFORE auth resolution so
    # unauth and auth probes both get 404 in production — otherwise the
    # 401/404 asymmetry (401 without token, 404 with valid token) would leak
    # the endpoint's existence.
    if not is_development_env():
        raise HTTPException(status_code=404)
    auth = await resolve_auth_context(request)
    return WhoAmIResponse(
        user_id=auth.user_id,
        email=auth.email,
        org_id=auth.org_id,
        groups=auth.groups,
    )


@router.post(
    "/auth/route",
    response_model=SignInRouteResponse,
    responses={
        422: {"description": "email failed format validation"},
        503: {"description": "Staff sign-in is not configured (STAFF_APP_URL)"},
    },
)
@public
@limiter.limit("20/minute")  # type: ignore[untyped-decorator]
async def route_sign_in(
    request: Request, response: Response, body: SignInRouteRequest
) -> SignInRouteResponse:
    """Tell the shared sign-in page which login to start, from the email's domain.

    A routing hint only: it looks at the domain, never checks whether the
    account exists, and grants nothing. Authorization happens after Okta login.
    """
    audience = route_for_email(str(body.email), staff_domains_from_env())
    if audience == "customer":
        return SignInRouteResponse(audience="customer", login_url=API_PATHS_AUTH_LOGIN)
    staff_app_url = os.getenv("STAFF_APP_URL", "").rstrip("/")
    if not staff_app_url:
        raise HTTPException(status_code=503, detail="Staff sign-in is not configured")
    return SignInRouteResponse(audience="staff", login_url=f"{staff_app_url}{API_PATHS_AUTH_LOGIN}")
