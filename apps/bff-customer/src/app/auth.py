from __future__ import annotations

import base64
import json
import os
from typing import Annotated

from app.logging import get_logger
from auth_core.oidc import (
    AuthContext,
    auth_context_from_claims,
    is_development_env,
    jwks_clients,
    verify_oidc_token,
)
from auth_core.session_login import (
    optional_auth_context,
    require_same_origin,
)
from auth_core.session_login.deps import get_settings as get_session_settings
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt.exceptions import InvalidTokenError, PyJWKClientError
from onboard_logging import bind_user_context

__all__ = ["AuthContext", "is_development_env"]  # re-exported for existing importers

logger = get_logger(__name__)

# Where the interceptor's resolver (app.authz_wiring) leaves the caller it already resolved, so the
# handler's CurrentUser does not resolve (and read the session store) a second time.
AUTH_CONTEXT_STATE = "auth_context"

# Shared with auth_core so tests (and any other caller) clear one cache.
_jwks_clients = jwks_clients


def is_mock_mode() -> bool:
    # Only MOCK_AUTH gates the mock auth path. DEMO_MODE used to be folded
    # in here, which meant a deployed stack with demoMode=true in Pulumi
    # config could silently enable /auth/mock-token even with Supabase
    # active. The two flags control different things — see is_demo_mode.
    if not is_development_env():
        return False
    return os.getenv("MOCK_AUTH", "false").lower() == "true"


def is_demo_mode() -> bool:
    # Gate for dev-only diagnostic endpoints like /debug/controls.
    # Deliberately separate from is_mock_mode (DEMO_MODE != MOCK_AUTH).
    if not is_development_env():
        return False
    return os.getenv("DEMO_MODE", "false").lower() == "true"


def _decode_jwt_payload(token: str) -> dict[str, object]:
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("Invalid JWT format")
    payload_b64 = parts[1]
    padding = 4 - len(payload_b64) % 4
    if padding != 4:
        payload_b64 += "=" * padding
    payload_bytes = base64.urlsafe_b64decode(payload_b64)
    return json.loads(payload_bytes)  # type: ignore[no-any-return]


def _verify_oidc_token(token: str) -> dict[str, object]:
    jwks_url = os.getenv("OIDC_JWKS_URL")
    issuer = os.getenv("OIDC_ISSUER")
    # Audience is optional: WorkOS AuthKit access tokens omit the aud claim,
    # so we skip the audience check when OIDC_AUDIENCE is not configured.
    # Supabase, Auth0, and Okta all include aud — set it for those.
    audience = os.getenv("OIDC_AUDIENCE")
    # Client id (Okta's `cid` claim) pins the token to this app's own OAuth
    # client. Set it whenever other apps share this authorization server: their
    # access tokens carry the same `aud`, so only `cid` tells them apart.
    # Optional because Supabase/WorkOS tokens have no `cid`.
    client_id = os.getenv("OIDC_CLIENT_ID") or None
    if not (jwks_url and issuer):
        raise HTTPException(status_code=500, detail="Server misconfiguration")
    return verify_oidc_token(
        token, jwks_url=jwks_url, issuer=issuer, audience=audience, client_id=client_id
    )


def get_auth_context(request: Request) -> AuthContext:
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid Authorization header")

    token = auth_header[7:]

    try:
        if is_mock_mode():
            logger.warning("mock_auth_active — not for production use")
            payload = _decode_jwt_payload(token)
        else:
            payload = _verify_oidc_token(token)

        context = auth_context_from_claims(payload, access_token=token)
        # ADR-0005: idp_user_id is the immutable IdP user id (Okta `uid`, else `sub`): the value
        # iam.user.idp_user_id stores. `sub` alone can be email-shaped in Okta. The internal
        # iam.user.user_id is unknown here; bind it once the user is resolved from the database.
        bind_user_context(
            request.scope,
            idp_user_id=context.link_key,
            customer_id=request.path_params.get("customer_id"),
        )
        return context
    except HTTPException:
        raise
    except (
        InvalidTokenError,
        PyJWKClientError,
        OSError,  # urllib raises URLError (an OSError) on JWKS fetch failure
        ValueError,
        json.JSONDecodeError,
        KeyError,
    ) as e:
        logger.warning("auth_failure", error=str(e))
        raise HTTPException(status_code=401, detail="Invalid or expired token") from e


# Bearer-token security scheme registered with FastAPI so OpenAPI/Swagger
# surfaces (a) a lock icon next to every authed route, and (b) an
# "Authorize" button that accepts a token for in-docs exploration.
# auto_error=False preserves our 401 contract: HTTPBearer's default 403 on
# missing header would mask the 401 "Missing or invalid Authorization
# header" we already emit, and would change tests that assert 401.
bearer_scheme = HTTPBearer(
    bearerFormat="JWT",
    auto_error=False,
    description=(
        "Bearer JWT. When mock auth is enabled (ENVIRONMENT=local|development|dev "
        "AND MOCK_AUTH=true), mint one via POST /auth/mock-token. Otherwise pass an "
        "IdP-issued OIDC token that the server validates against OIDC_JWKS_URL."
    ),
)


async def resolve_auth_context(request: Request) -> AuthContext:
    """Who is calling: the server-side session cookie first, then Authorization: Bearer.

    The cookie is the normal path for the customer web app (the backend did the
    Okta handshake). Bearer stays for mock mode, tests, Swagger and the deployed
    Supabase bridge. If both are sent, the cookie wins.
    """
    cookie_error: HTTPException | None = None
    try:
        context = await optional_auth_context(request)
    except HTTPException as e:
        if e.status_code != 401:
            # Only "this cookie is not a valid session" may fall back to Bearer. A 503 (the
            # session store is down) or a 403 must reach the caller, never become a second try.
            raise
        # A cookie was sent but its session is gone/expired: fall back to Bearer if
        # there is one, otherwise report that the session is invalid.
        context, cookie_error = None, e

    if context is not None:
        # Same as the Bearer path (get_auth_context): every log line of this request, a denial
        # included, carries who it was (the IdP user id, never an email) and the customer asked
        # for. Bound before the Origin check so a refused request is attributed too.
        bind_user_context(
            request.scope,
            idp_user_id=context.link_key,
            customer_id=request.path_params.get("customer_id"),
        )
        # Cookies are sent automatically by browsers, so state-changing requests
        # need the Origin check (Bearer requests are not exposed to CSRF).
        require_same_origin(request, get_session_settings(request))
        return context

    if cookie_error is not None and not request.headers.get("Authorization", "").startswith(
        "Bearer "
    ):
        raise cookie_error
    return get_auth_context(request)


async def _authed_user(
    request: Request,
    _: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> AuthContext:
    # The HTTPBearer dep's only job here is the OpenAPI signal; the Bearer branch
    # is still validated by get_auth_context reading request.headers directly, so
    # all JWKS caching, mock-mode handling, and error shapes stay centralized there.
    cached: AuthContext | None = getattr(request.state, AUTH_CONTEXT_STATE, None)
    if cached is not None:
        return cached
    return await resolve_auth_context(request)


# Convenience alias for authed route handlers:
#   async def handler(request: Request, user: CurrentUser) -> ...
CurrentUser = Annotated[AuthContext, Depends(_authed_user)]
