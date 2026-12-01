"""LOCAL DEV ONLY: POST /auth/mock-token mints a signed Bearer JWT for any email.

It stands in for Okta in local development and in the test suite. It is not part of the
production API: `app.devtools.install_devtools` mounts it only in a development environment, and
the handler still answers 404 unless MOCK_AUTH=true (so it is not enumerable even then).
"""

from __future__ import annotations

import os
import time
from typing import Any

import jwt
from app.auth import is_mock_mode
from app.limiter import limiter
from authz_core import public
from fastapi import APIRouter, Body, HTTPException, Request, Response
from fastapi.openapi.models import Example
from pydantic import BaseModel, EmailStr

router = APIRouter()


class MockTokenRequest(BaseModel):
    email: EmailStr


class MockTokenResponse(BaseModel):
    token: str
    expires_in: int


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
