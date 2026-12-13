"""Okta OIDC client: authorize URL, code exchange, refresh, revoke.

Every call to Okta's token endpoint goes through `_token_request`. That is the
single place DPoP proof headers (RFC 9449) are added, when a key is passed.
"""

from __future__ import annotations

import base64
import hashlib
import re
import secrets
from dataclasses import dataclass, field
from urllib.parse import urlencode

import httpx

from auth_core.session_login.dpop import DPoPKey, make_proof
from auth_core.session_login.settings import Settings


class TokenError(RuntimeError):
    """Okta rejected a token request.

    ``status_code``, ``oauth_error`` and ``oauth_error_description`` carry the standard
    OAuth error fields (RFC 6749 section 5.2) so a failed login can be diagnosed from
    the logs. They are never the raw response body.
    """

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        oauth_error: str | None = None,
        oauth_error_description: str | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.oauth_error = oauth_error
        self.oauth_error_description = oauth_error_description


_OAUTH_ERROR_RE = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")
_MAX_DESCRIPTION_CHARS = 200


def _oauth_error_fields(resp: httpx.Response) -> tuple[str | None, str | None]:
    """Pull only ``error`` and ``error_description`` from an OAuth error response."""
    try:
        body = resp.json()
    except ValueError:
        return None, None
    if not isinstance(body, dict):
        return None, None
    error = body.get("error")
    description = body.get("error_description")
    return (
        error if isinstance(error, str) and _OAUTH_ERROR_RE.fullmatch(error) else None,
        description[:_MAX_DESCRIPTION_CHARS] if isinstance(description, str) else None,
    )


class TokenEndpointUnavailable(TokenError):
    """Okta could not be reached, or answered with a server error: not a verdict on the token."""


@dataclass
class TokenSet:
    access_token: str = field(repr=False)
    id_token: str = field(repr=False)
    refresh_token: str | None = field(repr=False)
    expires_in: int = 3600
    token_type: str = "Bearer"


def new_pkce_pair() -> tuple[str, str]:
    """Return (verifier, S256 challenge). PKCE stays on as defense in depth."""
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def build_authorize_url(
    settings: Settings,
    *,
    state: str,
    nonce: str,
    challenge: str,
    login_hint: str | None = None,
) -> str:
    params = {
        "client_id": settings.client_id,
        "response_type": "code",
        "scope": settings.scopes,
        "redirect_uri": settings.redirect_uri,
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    if login_hint:
        # Pre-fills the username and lets Okta's IdP routing rules send the user
        # straight to their identity provider (e.g. McKesson's, for staff).
        params["login_hint"] = login_hint
    return f"{settings.authorize_url}?{urlencode(params)}"


async def _token_request(
    client: httpx.AsyncClient,
    url: str,
    settings: Settings,
    data: dict[str, str],
    dpop_key: DPoPKey | None = None,
) -> dict[str, object]:
    body = {"client_id": settings.client_id, "client_secret": settings.client_secret, **data}
    nonce: str | None = None
    # With DPoP, Okta may demand a server nonce (400 use_dpop_nonce): retry once with it.
    for _attempt in range(2):
        headers = {"Accept": "application/json"}
        if dpop_key is not None:
            headers["DPoP"] = make_proof(dpop_key, method="POST", url=url, nonce=nonce)
        try:
            resp = await client.post(url, data=body, headers=headers)
        except httpx.HTTPError as e:
            raise TokenEndpointUnavailable("token endpoint unreachable") from e
        new_nonce = resp.headers.get("dpop-nonce")
        if dpop_key is not None and resp.status_code in (400, 401) and new_nonce and not nonce:
            nonce = new_nonce
            continue
        break
    if resp.status_code >= 500:
        raise TokenEndpointUnavailable(f"token endpoint returned {resp.status_code}")
    if resp.status_code != 200:
        # Never include the response body: it can echo credentials. Only the two
        # standard OAuth error fields are kept, so a failure can be diagnosed.
        oauth_error, oauth_error_description = _oauth_error_fields(resp)
        raise TokenError(
            f"token endpoint returned {resp.status_code}",
            status_code=resp.status_code,
            oauth_error=oauth_error,
            oauth_error_description=oauth_error_description,
        )
    payload: dict[str, object] = resp.json()
    if dpop_key is not None and str(payload.get("token_type", "")).lower() != "dpop":
        raise TokenError("DPoP was requested but the token is not sender-constrained")
    return payload


def _to_token_set(payload: dict[str, object]) -> TokenSet:
    access = payload.get("access_token")
    if not isinstance(access, str) or not access:
        raise TokenError("token response has no access_token")
    id_token = payload.get("id_token")
    refresh = payload.get("refresh_token")
    expires = payload.get("expires_in")
    token_type = payload.get("token_type")
    return TokenSet(
        access_token=access,
        id_token=id_token if isinstance(id_token, str) else "",
        refresh_token=refresh if isinstance(refresh, str) else None,
        expires_in=expires if isinstance(expires, int) else 3600,
        token_type=token_type if isinstance(token_type, str) else "Bearer",
    )


async def exchange_code(
    client: httpx.AsyncClient,
    settings: Settings,
    *,
    code: str,
    verifier: str,
    dpop_key: DPoPKey | None = None,
) -> TokenSet:
    payload = await _token_request(
        client,
        settings.token_url,
        settings,
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": settings.redirect_uri,
            "code_verifier": verifier,
        },
        dpop_key,
    )
    return _to_token_set(payload)


async def exchange_interaction_code(
    client: httpx.AsyncClient,
    settings: Settings,
    *,
    interaction_code: str,
    verifier: str,
    dpop_key: DPoPKey | None = None,
) -> TokenSet:
    """Redeem the code Okta Identity Engine hands the browser (okta-auth-js) after sign-in.

    The browser holds the PKCE verifier it generated; the client secret stays here.
    """
    payload = await _token_request(
        client,
        settings.token_url,
        settings,
        {
            "grant_type": "interaction_code",
            "interaction_code": interaction_code,
            "code_verifier": verifier,
        },
        dpop_key,
    )
    return _to_token_set(payload)


async def refresh_tokens(
    client: httpx.AsyncClient,
    settings: Settings,
    *,
    refresh_token: str,
    dpop_key: DPoPKey | None = None,
) -> TokenSet:
    payload = await _token_request(
        client,
        settings.token_url,
        settings,
        {"grant_type": "refresh_token", "refresh_token": refresh_token, "scope": settings.scopes},
        dpop_key,
    )
    return _to_token_set(payload)


async def revoke_token(
    client: httpx.AsyncClient, settings: Settings, *, token: str, hint: str
) -> None:
    """Best effort: a failed revoke must not block logout."""
    try:
        await client.post(
            settings.revoke_url,
            data={
                "client_id": settings.client_id,
                "client_secret": settings.client_secret,
                "token": token,
                "token_type_hint": hint,
            },
        )
    except httpx.HTTPError:
        return
