from __future__ import annotations

import os
import time
from typing import Any

import jwt
from app.auth import bearer_scheme, is_development_env, is_mock_mode, resolve_auth_context
from app.limiter import limiter
from auth_core.routing import Audience, route_for_email, staff_domains_from_env
from authz_core import public
from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response
from fastapi.openapi.models import Example
from pydantic import BaseModel, EmailStr

router = APIRouter()

API_PATHS_AUTH_LOGIN = "/auth/login"


class MockTokenRequest(BaseModel):
    email: EmailStr


class MockTokenResponse(BaseModel):
    token: str
    expires_in: int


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


_MOCK_TOKEN_REQUEST_EXAMPLES: dict[str, Example] = {
    "demo_user": Example(
        summary=(
            "Issue a mock JWT for the canonical demo user. The route derives "
            "`sub` from the email's local-part, so `demo@example.com` becomes "
            "`user-demo` — the user_id that owns every seeded onboarding "
            "session. Outside DEMO_MODE this is the only email that grants "
            "access to the seeded fixtures via /onboarding/*; with DEMO_MODE "
            "on, any authed token works because the onboarding routes relax "
            "ownership to `user-demo`."
        ),
        value={"email": "demo@example.com"},
    ),
    "non_demo_user": Example(
        summary=(
            "Mint a token for any other email. The local-part derivation "
            "still applies: `dr.patel@patelretina.example` becomes "
            "`user-dr.patel`. This token can't reach the seeded sessions "
            "outside DEMO_MODE (those are owned by `user-demo`); useful "
            "for testing as a fresh, non-seed user."
        ),
        value={"email": "dr.patel@patelretina.example"},
    ),
}

_MOCK_TOKEN_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {
        "content": {
            "application/json": {
                "examples": {
                    "mock_token": {
                        "summary": "Signed HS256 JWT, 1-hour TTL",
                        "value": {
                            "token": (
                                "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
                                "eyJzdWIiOiJ1c2VyLWRyLnBhdGVsIiwiZXhwIjoxNzc..."
                                ".signature"
                            ),
                            "expires_in": 3600,
                        },
                    }
                }
            }
        }
    },
    404: {"description": "Mock auth disabled in this environment"},
    422: {
        "description": "email failed format validation",
        "content": {
            "application/json": {
                "example": {
                    "detail": [
                        {
                            "type": "value_error",
                            "loc": ["body", "email"],
                            "msg": (
                                "value is not a valid email address: "
                                "An email address must have an @-sign."
                            ),
                            "input": "not-an-email",
                            "ctx": {"reason": "An email address must have an @-sign."},
                        }
                    ]
                }
            }
        },
    },
    500: {"description": "JWT_SECRET not configured"},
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
    "/auth/mock-token",
    response_model=MockTokenResponse,
    responses=_MOCK_TOKEN_RESPONSES,
)
@public
@limiter.limit("20/minute")  # type: ignore[untyped-decorator]
async def mock_token(
    request: Request,
    response: Response,
    body: MockTokenRequest = Body(openapi_examples=_MOCK_TOKEN_REQUEST_EXAMPLES),
) -> MockTokenResponse:
    if not is_mock_mode():
        # Return 404 (not 403) so the route is not enumerable in production:
        # 403 confirms the endpoint exists and leaks API surface; 404 looks
        # like any other missing path.
        raise HTTPException(status_code=404, detail="Not Found")

    now = int(time.time())
    # No fallback secret: a hardcoded default is publicly known once the
    # source is read and could be used to forge tokens if it ever leaked
    # into a non-dev environment. Fail closed when JWT_SECRET is unset.
    secret = os.getenv("JWT_SECRET")
    if not secret:
        raise HTTPException(status_code=500, detail="Server misconfiguration")

    claims = {
        "iss": "https://mock.okta.example/oauth2/default",
        "sub": f"user-{body.email.split('@')[0]}",
        "aud": "api://default",
        "exp": now + 3600,
        "iat": now,
        "groups": ["onboarding:user"],
        "email": body.email,
        "org_id": "org-mock-001",
    }

    token = jwt.encode(claims, secret, algorithm="HS256")

    return MockTokenResponse(token=token, expires_in=3600)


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
