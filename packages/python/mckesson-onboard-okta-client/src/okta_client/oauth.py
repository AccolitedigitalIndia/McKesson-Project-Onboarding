"""OAuth 2.0 access tokens for the Okta Management API, from an API service app.

The service authenticates with a private key (`private_key_jwt`, RFC 7523) instead of a static
SSWS API token: it signs a short-lived client assertion, trades it at the org's token endpoint for
an access token limited to the granted scopes (for example `okta.users.manage`), and sends that as
`Authorization: Bearer`. The private key stays in the secrets store; nothing here logs it, the
assertion or the access token. It may be a PEM, or the JWK (JSON) Okta shows when it generates the
key; a JWK's `kid` is used unless a key id is given.

The API service app must be created in the Okta org with "Public key / Private key" client
authentication. With ``dpop=True`` the token request carries a DPoP proof and Okta issues a
sender-constrained token (see okta_client.dpop); the app's "Require DPoP header" setting must then
be on. With ``dpop=False`` (the default) the app's setting must be off.
"""

from __future__ import annotations

import asyncio
import json
import math
import time
import uuid
from collections.abc import Callable, Sequence
from typing import Any

import httpx
import jwt
import structlog
from cryptography.exceptions import UnsupportedAlgorithm

from okta_client.dpop import DPoPKey

log = structlog.get_logger(__name__)

_ASSERTION_TYPE = "urn:ietf:params:oauth:client-assertion-type:jwt-bearer"
# Okta accepts an assertion that lives at most 60 minutes; this one is used once, right away.
_ASSERTION_LIFETIME_SECONDS = 300
# Refresh a little before the token expires, so a call never leaves with a token about to lapse.
_EXPIRY_SKEW_SECONDS = 60
_SUPPORTED_ALGORITHMS = frozenset({"RS256", "RS384", "RS512", "ES256", "ES384", "ES512"})


class OktaTokenError(Exception):
    """The access token could not be obtained.

    ``retryable`` is True for an outage or a rate limit (try again later), False when the
    credentials themselves are refused (wrong client id, key not registered, scope not granted).
    ``code`` is Okta's OAuth ``error`` (for example ``invalid_client``). ``status_code`` is None
    when Okta never answered usably (a bad key, an unreachable endpoint, a malformed reply).
    No secrets.
    """

    def __init__(
        self,
        message: str,
        *,
        retryable: bool,
        status_code: int | None = None,
        code: str | None = None,
        response: httpx.Response | None = None,
    ):
        super().__init__(message)
        self.retryable = retryable
        self.status_code = status_code
        self.code = code
        # The token endpoint's reply, kept so the caller can honour its Retry-After header.
        self.response = response


class OktaOAuthTokenProvider:
    """Issues and caches Management API access tokens for one Okta org."""

    def __init__(
        self,
        http: httpx.AsyncClient,
        *,
        org_url: str,
        client_id: str,
        private_key: str,
        scopes: Sequence[str],
        key_id: str | None = None,
        algorithm: str = "RS256",
        clock: Callable[[], float] | None = None,
        dpop: bool = False,
    ):
        if algorithm not in _SUPPORTED_ALGORITHMS:
            raise ValueError(f"unsupported signing algorithm {algorithm!r}")
        if not scopes:
            raise ValueError("at least one scope is required")
        self._http = http
        self._token_url = f"{org_url.rstrip('/')}/oauth2/v1/token"
        self._client_id = client_id
        self._private_key = private_key
        self._scopes = " ".join(scopes)
        self._key_id = key_id
        self._algorithm = algorithm
        self._clock = clock or time.time
        self._token: str | None = None
        self._refresh_at = 0.0
        # One refresh at a time: concurrent callers wait for it instead of each asking Okta.
        self._lock = asyncio.Lock()
        # DPoP: one key for the life of the process (generating it can only fail here, at
        # startup) and the last nonce a server asked for.
        self._dpop_key = DPoPKey() if dpop else None
        self._dpop_nonce: str | None = None
        # Fail at startup, not on the first Okta call, when the key cannot be used.
        self._assertion()

    def _assertion(self) -> str:
        now = int(self._clock())
        claims = {
            "iss": self._client_id,
            "sub": self._client_id,
            "aud": self._token_url,
            "iat": now,
            "exp": now + _ASSERTION_LIFETIME_SECONDS,
            "jti": uuid.uuid4().hex,
        }
        try:
            key, jwk_kid = _load_signing_key(self._private_key, self._algorithm)
            kid = self._key_id or jwk_kid
            headers = {"kid": kid} if kid else None
            return jwt.encode(claims, key, algorithm=self._algorithm, headers=headers)
        except (
            ValueError,  # includes json errors
            TypeError,
            jwt.PyJWTError,
            UnsupportedAlgorithm,
        ) as exc:
            # The key is unreadable or does not fit the algorithm: a configuration error.
            log.error("okta_token_request_failed", reason="bad_key", error_type=type(exc).__name__)
            raise OktaTokenError(
                f"cannot sign the client assertion ({type(exc).__name__})", retryable=False
            ) from exc

    @property
    def dpop_enabled(self) -> bool:
        return self._dpop_key is not None

    def dpop_proof(self, method: str, url: str, access_token: str) -> str:
        """A proof for one Management API call made with ``access_token`` (DPoP on only)."""
        if self._dpop_key is None:
            raise RuntimeError("DPoP is not enabled")
        return self._dpop_key.proof(
            method=method, url=url, nonce=self._dpop_nonce, access_token=access_token
        )

    def remember_nonce(self, nonce: str | None) -> None:
        """Keep the nonce a server sent (``DPoP-Nonce`` header) for the next proof."""
        if nonce:
            self._dpop_nonce = nonce

    def invalidate(self, rejected: str | None = None) -> None:
        """Forget the cached token because Okta answered 401 for ``rejected``.

        If another caller has already replaced that token, the newer one is kept. Without
        ``rejected`` the cached token is dropped whatever it is.
        """
        if rejected is not None and self._token != rejected:
            return
        self._token = None
        self._refresh_at = 0.0

    def _fresh(self) -> bool:
        return self._token is not None and self._clock() < self._refresh_at

    async def get_token(self) -> str:
        """A valid access token, requesting a new one only when the cached one is about to lapse."""
        if self._fresh():
            assert self._token is not None  # noqa: S101 - _fresh() checked it
            return self._token
        async with self._lock:
            if self._fresh():  # another caller refreshed while this one waited
                assert self._token is not None  # noqa: S101 - _fresh() checked it
                return self._token
            return await self._request_token()

    def _token_form(self) -> dict[str, str]:
        """The token request's form, with a client assertion signed for this attempt only."""
        return {
            "grant_type": "client_credentials",
            "scope": self._scopes,
            "client_assertion_type": _ASSERTION_TYPE,
            "client_assertion": self._assertion(),
        }

    async def _post_token(self) -> httpx.Response:
        """POST the token request; with DPoP, add the proof and answer a nonce challenge once.

        Every attempt signs its own assertion: Okta spends an assertion (its ``jti``) on first
        sight, nonce challenge included, so the retry must not repeat it (MPL339-D17).
        """
        headers = {"Accept": "application/json"}
        if self._dpop_key is None:
            return await self._http.post(self._token_url, data=self._token_form(), headers=headers)
        for attempt in (1, 2):
            headers["DPoP"] = self._dpop_key.proof(
                method="POST", url=self._token_url, nonce=self._dpop_nonce
            )
            response = await self._http.post(
                self._token_url, data=self._token_form(), headers=headers
            )
            nonce = response.headers.get("dpop-nonce")
            self.remember_nonce(nonce)
            if (
                attempt == 1
                and nonce
                and response.status_code == 400
                and _json_object(response).get("error") == "use_dpop_nonce"
            ):
                continue
            break
        return response

    async def _request_token(self) -> str:
        started = time.perf_counter()
        try:
            response = await self._post_token()
        except httpx.HTTPError as exc:
            log.error(
                "okta_token_request_failed",
                reason="unreachable",
                error_type=type(exc).__name__,
                duration_ms=round((time.perf_counter() - started) * 1000),
            )
            raise OktaTokenError("Okta token endpoint unreachable", retryable=True) from exc

        duration_ms = round((time.perf_counter() - started) * 1000)
        body = _json_object(response)
        if not response.is_success:
            code = body.get("error")
            retryable = response.status_code == 429 or response.status_code >= 500
            log.error(
                "okta_token_request_failed",
                reason="bad_status",
                status_code=response.status_code,
                okta_error=code if isinstance(code, str) else None,
                duration_ms=duration_ms,
            )
            raise OktaTokenError(
                f"Okta token endpoint returned HTTP {response.status_code}",
                retryable=retryable,
                status_code=response.status_code,
                code=code if isinstance(code, str) else None,
                response=response,
            )

        token = body.get("access_token")
        expires_in = body.get("expires_in")
        if (
            not isinstance(token, str)
            or not token
            or isinstance(expires_in, bool)
            or not isinstance(expires_in, int | float)
            or not math.isfinite(expires_in)
            or expires_in <= 0
        ):
            log.error("okta_token_request_failed", reason="bad_response", duration_ms=duration_ms)
            raise OktaTokenError("Okta token response is malformed", retryable=False)

        # A mismatch with the Okta app's DPoP setting fails loudly (Okta would refuse the calls).
        token_type = body.get("token_type")
        expected_type = "DPoP" if self.dpop_enabled else "Bearer"
        is_dpop = isinstance(token_type, str) and token_type.lower() == "dpop"
        if is_dpop != self.dpop_enabled:
            log.error(
                "okta_token_request_failed",
                reason="token_type_mismatch",
                expected=expected_type,
                duration_ms=duration_ms,
            )
            raise OktaTokenError(
                f"Okta issued a {token_type!r} token but {expected_type} was expected: "
                "OKTA_DPOP_ENABLED and the Okta app's DPoP setting must match",
                retryable=False,
            )

        lifetime = float(expires_in)
        self._token = token
        # Refresh shortly before expiry; for a very short-lived token, after half its life, so
        # a valid token is still cached instead of being fetched again on every call.
        self._refresh_at = self._clock() + lifetime - min(_EXPIRY_SKEW_SECONDS, lifetime / 2)
        log.info("okta_token_issued", expires_in=int(expires_in), duration_ms=duration_ms)
        return token


def _load_signing_key(private_key: str, algorithm: str) -> tuple[Any, str | None]:
    """The key object to sign with, and the key id carried by a JWK (None for a PEM).

    Raises ValueError / TypeError / jwt.PyJWTError when the text is not a usable private key.
    """
    text = private_key.strip()
    if not text.startswith("{"):
        return text, None  # PEM: PyJWT reads it
    jwk = json.loads(text)
    if not isinstance(jwk, dict) or "d" not in jwk:
        raise ValueError("the JWK has no private part")
    kid = jwk.get("kid")
    algorithms = jwt.get_algorithm_by_name(algorithm)
    return algorithms.from_jwk(text), kid if isinstance(kid, str) else None


def _json_object(response: httpx.Response) -> dict[str, Any]:
    try:
        body = response.json()
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}
