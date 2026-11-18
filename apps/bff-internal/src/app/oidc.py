"""Okta OIDC client: authorize URL, code exchange, refresh, revoke.

Every call to Okta's token endpoint goes through `_token_request`. That is the
single place to add DPoP proof headers later (RFC 9449).
"""

from __future__ import annotations

import base64
import hashlib
import secrets
from dataclasses import dataclass, field
from urllib.parse import urlencode

import httpx
from app.config import Settings

SCOPES = "openid profile email offline_access"


class TokenError(RuntimeError):
    """Okta rejected a token request."""


@dataclass
class TokenSet:
    access_token: str = field(repr=False)
    id_token: str = field(repr=False)
    refresh_token: str | None = field(repr=False)
    expires_in: int = 3600


def new_pkce_pair() -> tuple[str, str]:
    """Return (verifier, S256 challenge). PKCE stays on as defense in depth."""
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def build_authorize_url(settings: Settings, *, state: str, nonce: str, challenge: str) -> str:
    query = urlencode(
        {
            "client_id": settings.client_id,
            "response_type": "code",
            "scope": SCOPES,
            "redirect_uri": settings.redirect_uri,
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
    )
    return f"{settings.authorize_url}?{query}"


async def _token_request(
    client: httpx.AsyncClient, url: str, settings: Settings, data: dict[str, str]
) -> dict[str, object]:
    # DPoP hook point: add a `DPoP` proof header here when it is enabled.
    body = {"client_id": settings.client_id, "client_secret": settings.client_secret, **data}
    try:
        resp = await client.post(url, data=body, headers={"Accept": "application/json"})
    except httpx.HTTPError as e:
        raise TokenError("token endpoint unreachable") from e
    if resp.status_code != 200:
        # Never include the response body: it can echo credentials.
        raise TokenError(f"token endpoint returned {resp.status_code}")
    payload: dict[str, object] = resp.json()
    return payload


def _to_token_set(payload: dict[str, object]) -> TokenSet:
    access = payload.get("access_token")
    if not isinstance(access, str) or not access:
        raise TokenError("token response has no access_token")
    id_token = payload.get("id_token")
    refresh = payload.get("refresh_token")
    expires = payload.get("expires_in")
    return TokenSet(
        access_token=access,
        id_token=id_token if isinstance(id_token, str) else "",
        refresh_token=refresh if isinstance(refresh, str) else None,
        expires_in=expires if isinstance(expires, int) else 3600,
    )


async def exchange_code(
    client: httpx.AsyncClient, settings: Settings, *, code: str, verifier: str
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
    )
    return _to_token_set(payload)


async def refresh_tokens(
    client: httpx.AsyncClient, settings: Settings, *, refresh_token: str
) -> TokenSet:
    payload = await _token_request(
        client,
        settings.token_url,
        settings,
        {"grant_type": "refresh_token", "refresh_token": refresh_token, "scope": SCOPES},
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
