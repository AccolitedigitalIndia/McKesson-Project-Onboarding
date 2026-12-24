"""OIDC access/ID token verification and the auth context built from it.

Vendor-neutral: the caller supplies the JWKS URL, issuer and audience, so each
BFF trusts exactly one identity provider (workforce Okta for bff-internal,
customer Okta for bff-customer).
"""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass, field

import jwt
from jwt import PyJWKClient

# RS256 is the OIDC baseline; ES256 is preferred by newer IdPs. HS256 is
# intentionally excluded: JWKS distributes public keys, so symmetric algorithms
# have no place here.
OIDC_ALGORITHMS = ["RS256", "ES256"]

# Tolerance for clock difference between this server and the IdP, in seconds. Without it a token
# the IdP issued a moment ago (`iat`/`nbf` a few seconds ahead of our clock) is rejected as "not yet
# valid" and sign-in fails. Applies to `exp`, `nbf` and `iat`; kept small so expired tokens still
# fail promptly.
CLOCK_SKEW_LEEWAY_SECONDS = 60

# PyJWKClient caches keys internally (5min lifespan by default); we cache the
# client itself per URL to reuse those internal caches across requests.
jwks_clients: dict[str, PyJWKClient] = {}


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
    # IdPs that don't send it.
    idp_user_id: str = ""
    # Set by a backend that keeps no group list (server-side sessions in the database): the
    # answer to "is this McKesson staff", taken from the user row. None means "decide from
    # `groups`" (Bearer tokens and the in-memory login).
    is_internal: bool | None = None
    # The internal `onboard.user` row id, when the backend knows it. Never the Okta id.
    user_uid: uuid.UUID | None = None
    # Display name from the ID token or the user row; empty when unknown.
    name: str = ""
    # The `onboard.user_session` row of this request, when the backend keeps sessions in the
    # database (a Bearer token and the in-memory login have none). An id only: it names the row
    # that holds per-session choices such as the role whose dashboard the person works in.
    session_uid: uuid.UUID | None = None

    @property
    def link_key(self) -> str:
        """Stable identity used to bind a user to a customer."""
        return self.idp_user_id or self.user_id


def is_development_env() -> bool:
    """True only on a developer's machine (``ENVIRONMENT=local``).

    Demo mode and /docs hang off this. ``dev`` and
    ``development`` are deployed environments, so they get none of it.
    """
    # SECURITY: default to "production" so a missing ENVIRONMENT var cannot
    # silently activate dev-only behavior. Devs must set ENVIRONMENT explicitly.
    environment = os.getenv("ENVIRONMENT", "production").strip().lower()
    return environment == "local"


def verify_oidc_token(
    token: str,
    *,
    jwks_url: str,
    issuer: str,
    audience: str | None,
    nonce: str | None = None,
    client_id: str | None = None,
) -> dict[str, object]:
    """Verify signature, issuer, expiry and (when given) audience, nonce and client id.

    `audience=None` skips the audience check. That exists only for IdPs whose
    tokens omit `aud`; callers that can must pass an audience.

    `client_id` pins the token to one OAuth client via its `cid` claim (Okta
    access tokens carry it). It matters when several apps share one
    authorization server: their access tokens then share the same `aud`, and
    `cid` is what tells them apart. When set, a missing or different `cid` is
    rejected.
    """
    client = jwks_clients.get(jwks_url)
    if client is None:
        client = PyJWKClient(jwks_url)
        jwks_clients[jwks_url] = client

    signing_key = client.get_signing_key_from_jwt(token)
    decode_kwargs: dict[str, object] = {
        "algorithms": OIDC_ALGORITHMS,
        "issuer": issuer,
        "leeway": CLOCK_SKEW_LEEWAY_SECONDS,
    }
    if audience:
        decode_kwargs["audience"] = audience
    else:
        decode_kwargs["options"] = {"verify_aud": False}
    claims: dict[str, object] = jwt.decode(token, signing_key.key, **decode_kwargs)  # type: ignore[arg-type]
    if nonce is not None and claims.get("nonce") != nonce:
        raise jwt.InvalidTokenError("nonce mismatch")
    if client_id is not None and claims.get("cid") != client_id:
        raise jwt.InvalidTokenError("client id (cid) mismatch")
    return claims


def auth_context_from_claims(claims: dict[str, object], access_token: str = "") -> AuthContext:
    """Build an AuthContext from verified claims.

    Okta issues custom claims (groups, org_id) at the top level of the token.
    Only top-level claims are trusted: they are signed by the IdP's
    authorization server.
    """
    # An address the IdP says it has not verified is no identity: the email is only ever used to
    # find the caller's own row, so it is dropped (the claim is absent from many Okta tokens, and
    # only an explicit false counts, as with /userinfo).
    email = "" if claims.get("email_verified") is False else str(claims.get("email", ""))
    return AuthContext(
        user_id=str(claims.get("sub", "")),
        org_id=str(claims.get("org_id") or ""),
        email=email,
        groups=list(claims.get("groups") or []),  # type: ignore[call-overload]
        access_token=access_token,
        idp_user_id=str(claims.get("uid") or ""),
    )


_DEFAULT_INTERNAL_GROUPS = "onboarding:admin"


def internal_groups() -> set[str]:
    raw = os.getenv("INTERNAL_GROUPS", _DEFAULT_INTERNAL_GROUPS)
    return {g.strip() for g in raw.split(",") if g.strip()}


def is_internal(user: AuthContext) -> bool:
    if user.is_internal is not None:
        return user.is_internal
    return bool(internal_groups() & set(user.groups))
