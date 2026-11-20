from __future__ import annotations

import base64
import json
import os
from dataclasses import dataclass, field
from typing import Annotated

import jwt
from app.logging import get_logger
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient
from jwt.exceptions import InvalidTokenError, PyJWKClientError
from onboard_logging import bind_user_context

logger = get_logger(__name__)

# Algorithms accepted for OIDC tokens. RS256 is the OIDC baseline; ES256 is
# preferred by newer IdPs (Supabase's default, WorkOS supports it) and has
# shorter signatures. HS256 is intentionally excluded — JWKS distributes
# public keys, so symmetric algorithms have no place here.
_OIDC_ALGORITHMS = ["RS256", "ES256"]

# PyJWKClient caches keys internally (5min lifespan by default); we cache the
# client itself per URL to reuse those internal caches across requests.
_jwks_clients: dict[str, PyJWKClient] = {}


@dataclass
class AuthContext:
    user_id: str
    org_id: str
    email: str
    groups: list[str]
    # Raw bearer token, kept so /userinfo can be called when the access token
    # carries no email claim. repr=False: must never reach logs.
    access_token: str = field(default="", repr=False)
    # Okta's permanent user id (the `uid` claim, e.g. 00u1abc...). On Okta custom
    # authorization servers the access token's `sub` is the login name (an email)
    # that can change, so customer links are bound to this instead. Empty for
    # IdPs/mock tokens that don't send it.
    idp_user_id: str = ""

    @property
    def link_key(self) -> str:
        """Stable identity used to bind a user to a customer."""
        return self.idp_user_id or self.user_id


def is_development_env() -> bool:
    # SECURITY: default to "production" so a missing ENVIRONMENT var cannot
    # silently activate dev-only behavior. Devs must set ENVIRONMENT explicitly.
    return os.getenv("ENVIRONMENT", "production").lower() in ("local", "development", "dev")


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
    if not (jwks_url and issuer):
        raise HTTPException(status_code=500, detail="Server misconfiguration")

    client = _jwks_clients.get(jwks_url)
    if client is None:
        client = PyJWKClient(jwks_url)
        _jwks_clients[jwks_url] = client

    signing_key = client.get_signing_key_from_jwt(token)
    decode_kwargs: dict[str, object] = {
        "algorithms": _OIDC_ALGORITHMS,
        "issuer": issuer,
    }
    if audience:
        decode_kwargs["audience"] = audience
    else:
        decode_kwargs["options"] = {"verify_aud": False}
    return jwt.decode(token, signing_key.key, **decode_kwargs)  # type: ignore[arg-type]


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

        # Okta issues custom claims (groups, org_id) at the top level of the
        # access token. Only top-level claims are trusted — they are signed by
        # the IdP's authorization server.
        context = AuthContext(
            user_id=str(payload.get("sub", "")),
            org_id=str(payload.get("org_id") or ""),
            email=str(payload.get("email", "")),
            groups=list(payload.get("groups") or []),  # type: ignore[arg-type]
            access_token=token,
            idp_user_id=str(payload.get("uid") or ""),
        )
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


def _authed_user(
    request: Request,
    _: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> AuthContext:
    # The HTTPBearer dep's only job here is the OpenAPI signal; credentials
    # are still validated by get_auth_context reading request.headers
    # directly, so all JWKS caching, mock-mode handling, and error shapes
    # stay centralized there.
    return get_auth_context(request)


# Convenience alias for authed route handlers:
#   async def handler(request: Request, user: CurrentUser) -> ...
CurrentUser = Annotated[AuthContext, Depends(_authed_user)]
