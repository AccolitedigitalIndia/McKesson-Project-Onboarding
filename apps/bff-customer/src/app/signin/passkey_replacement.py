"""Replace a lost passkey in Okta (3.12) through the Management API.

Used only after a customer said they cannot use their passkey (3.11) and then passed both
factors in this attempt (password and emailed code). The browser never calls the Management API
and never holds a token: it only creates the new passkey and hands it to the BFF routes. The
service app's key stays here, on the server.

Order is fixed, because Okta enrols and removes in separate calls and nothing here is atomic:

1. start the enrolment (Okta returns the browser's creation options);
2. activate it with what the browser made;
3. remove every other passkey on the account.

A failure before step 2 finishes changes nothing. A failure in step 3 leaves the new passkey
plus some old ones, never none; the customer can retry (the retry removes whatever is left) or
choose "Not now". The removed credential ids go into the audit event, because password plus
emailed code is enough to trigger this. This service sends no email: telling the owner is left
to Okta's "authenticator reset" notification email, which must be enabled in the org.
"""

from __future__ import annotations

import base64
import os
import time
from dataclasses import dataclass, field
from typing import Any

import httpx
from app.logging import get_logger
from app.signin.audit import audit
from app.signin.gateway import GatewayError
from auth_core.session_login import ConfigError
from okta_client import OktaError, OktaOAuthTokenProvider, OktaUsersApiClient

logger = get_logger(__name__)

_PENDING = "PENDING_ACTIVATION"
_ACTIVE = "ACTIVE"

# Sign-in methods the ID token's `amr` claim must list before a lost-passkey offer is made:
# the password and the emailed code. Okta's exact `amr` values must be confirmed against a real
# token from the org; set LOST_PASSKEY_REQUIRED_AMR (space or comma separated) to match.
_DEFAULT_REQUIRED_AMR = ("pwd", "email")


def required_amr() -> tuple[str, ...]:
    """The `amr` values a token must carry for the offer; an empty setting means the default.

    A setting that would weaken the control is refused: the password (`pwd`) and at least one
    other method (the emailed code) must both be required, so the offer can never rest on a
    single factor.
    """
    raw = tuple(os.getenv("LOST_PASSKEY_REQUIRED_AMR", "").replace(",", " ").split())
    if not raw:
        return _DEFAULT_REQUIRED_AMR
    methods = {m.lower() for m in raw}
    if "pwd" not in methods or len(methods) < 2:
        raise ConfigError(
            "LOST_PASSKEY_REQUIRED_AMR must name the password (pwd) and at least one other "
            "method (the emailed code); fewer would let one factor unlock a passkey replacement"
        )
    return raw


def missing_factors(claims: dict[str, Any], required: tuple[str, ...] | None = None) -> list[str]:
    """The required factors the ID token does not show. Empty: password and code were both used.

    A missing or malformed `amr` counts as every factor missing, so a token that says nothing
    never unlocks the replacement.
    """
    amr = claims.get("amr")
    used = {str(m).lower() for m in amr} if isinstance(amr, list) else set()
    return [f for f in (required or required_amr()) if f.lower() not in used]


@dataclass(frozen=True)
class OktaAdminSettings:
    """The Okta service app (private_key_jwt) the BFF uses for the Management API.

    A different app from the customer sign-in app (OKTA_CLIENT_ID / OKTA_CLIENT_SECRET). The
    scope needed is `okta.users.manage`; keep it that narrow. The scope covers every user, so the
    app's admin role must be a custom role limited to the customer group (docs/okta-setup.md).
    `dpop` (OKTA_ADMIN_DPOP_ENABLED, default false) sender-constrains its access token (RFC 9449);
    it must equal the app's "Require DPoP header" setting in Okta.
    """

    org_url: str
    client_id: str
    private_key: str = field(repr=False)
    key_id: str | None = None
    scopes: tuple[str, ...] = ("okta.users.manage",)
    # The relying-party ID set on Okta's FIDO2 authenticator (for example mck.dev-bounteous.com).
    # Okta's creation options carry only an RP name, so the browser would use the page's own host,
    # which differs when the app runs on a subdomain. Set, it is added to the options.
    rp_id: str | None = None
    dpop: bool = False


def replacement_disabled_on_purpose() -> bool:
    """PASSKEY_REPLACEMENT_DISABLED=true: run without the offer deliberately (no start-up error)."""
    return os.getenv("PASSKEY_REPLACEMENT_DISABLED", "").strip().lower() == "true"


def _is_placeholder(value: str) -> bool:
    """A value left as a template marker (REPLACE-ME, <client id>, CHANGE-ME), not a real one."""
    v = value.strip().upper().replace("_", "-")
    return v.startswith(("REPLACE-ME", "CHANGE-ME", "CHANGEME", "TODO")) or (
        v.startswith("<") and v.endswith(">")
    )


def load_admin_settings() -> OktaAdminSettings | None:
    """Read OKTA_ADMIN_*; None when not configured (the lost-passkey offer is then skipped).

    A placeholder counts as not configured, so a values file shipped with REPLACE-ME cannot pass
    the start-up check and then fail on the first customer.
    """
    org_url = os.getenv("OKTA_ADMIN_ORG_URL", "").strip().rstrip("/")
    client_id = os.getenv("OKTA_ADMIN_CLIENT_ID", "").strip()
    private_key = os.getenv("OKTA_ADMIN_PRIVATE_KEY", "").strip().replace("\\n", "\n")
    for name, value in (
        ("OKTA_ADMIN_ORG_URL", org_url),
        ("OKTA_ADMIN_CLIENT_ID", client_id),
        ("OKTA_ADMIN_PRIVATE_KEY", private_key),
    ):
        if value and _is_placeholder(value):
            logger.warning("passkey_replacement_placeholder_value", variable=name)
            return None
    if not (org_url and client_id and private_key):
        return None
    if not org_url.startswith("https://"):
        raise ConfigError("OKTA_ADMIN_ORG_URL must be an https:// URL")
    scopes = tuple(s for s in os.getenv("OKTA_ADMIN_SCOPES", "okta.users.manage").split() if s)
    return OktaAdminSettings(
        org_url=org_url,
        client_id=client_id,
        private_key=private_key,
        key_id=os.getenv("OKTA_ADMIN_KEY_ID", "").strip() or None,
        dpop=os.getenv("OKTA_ADMIN_DPOP_ENABLED", "").strip().lower() in ("1", "true", "yes", "on"),
        scopes=scopes or ("okta.users.manage",),
        rp_id=os.getenv("WEBAUTHN_RP_ID", "").strip().lower() or None,
    )


def build_okta_client(settings: OktaAdminSettings) -> OktaUsersApiClient:
    token_http = httpx.AsyncClient(timeout=10.0)
    provider = OktaOAuthTokenProvider(
        token_http,
        org_url=settings.org_url,
        client_id=settings.client_id,
        private_key=settings.private_key,
        scopes=settings.scopes,
        key_id=settings.key_id,
        dpop=settings.dpop,
    )
    return OktaUsersApiClient.from_config(org_url=settings.org_url, token_provider=provider)


def _b64(value: str) -> str:
    """base64url (what the browser sends) -> standard base64 with padding (what Okta takes)."""
    padded = value + "=" * (-len(value) % 4)
    return base64.b64encode(base64.urlsafe_b64decode(padded)).decode("ascii")


class PasskeyReplacer:
    def __init__(
        self,
        client: OktaUsersApiClient,
        *,
        rp_id: str | None = None,
    ) -> None:
        self._client = client
        self._rp_id = rp_id

    async def start(self, okta_user_id: str) -> tuple[str, dict[str, Any]]:
        """A pending passkey and its creation options. Earlier unfinished ones are dropped."""
        started = time.perf_counter()
        try:
            for factor in await self._client.list_webauthn_factors(okta_user_id):
                if factor.status == _PENDING:
                    await self._client.delete_factor(okta_user_id, factor.id)
            enrolment = await self._client.start_webauthn_enrolment(okta_user_id)
        except OktaError as e:
            logger.error(
                "passkey_replacement_failed",
                stage="start",
                error_type=type(e).__name__,
                status_code=e.status_code,
                idp_user_id=okta_user_id,
            )
            raise GatewayError("Okta could not start the passkey enrolment") from e
        logger.info(
            "passkey_replacement_started",
            idp_user_id=okta_user_id,
            duration_ms=round((time.perf_counter() - started) * 1000),
        )
        # Okta lists the account's existing passkeys as "already registered", and a browser then
        # refuses to create one on a device that holds any of them. Here the old ones are removed
        # right after the new one is active, so they must not block it.
        options = {**enrolment.creation_options, "excludeCredentials": []}
        if self._rp_id:
            options = {**options, "rp": {**(options.get("rp") or {}), "id": self._rp_id}}
        return enrolment.factor_id, options

    async def _is_active(self, okta_user_id: str, factor_id: str) -> bool:
        """Is this enrolment already an active passkey? False when Okta cannot be asked."""
        try:
            factors = await self._client.list_webauthn_factors(okta_user_id)
        except OktaError:
            return False
        return any(f.id == factor_id and f.status == _ACTIVE for f in factors)

    async def replace(
        self,
        okta_user_id: str,
        factor_id: str,
        credential: dict[str, Any],
        *,
        email_fp: str,
    ) -> list[str]:
        """Activate the new passkey, then remove every other one. Returns the removed ids."""
        started = time.perf_counter()
        response = credential.get("response")
        if not isinstance(response, dict):
            raise GatewayError("the new passkey has no response")
        try:
            attestation = _b64(str(response["attestationObject"]))
            client_data = _b64(str(response["clientDataJSON"]))
        except (KeyError, ValueError) as e:
            raise GatewayError("the new passkey is malformed") from e

        try:
            await self._client.activate_webauthn_enrolment(
                okta_user_id, factor_id, attestation=attestation, client_data=client_data
            )
        except OktaError as e:
            # A retry after step 3 failed finds the passkey already active, and Okta refuses to
            # activate it twice. That is not a failure of the new passkey: go on to remove the
            # old ones. Any other refusal changes nothing and fails the step.
            if not await self._is_active(okta_user_id, factor_id):
                logger.error(
                    "passkey_replacement_failed",
                    stage="activate",
                    error_type=type(e).__name__,
                    status_code=e.status_code,
                    idp_user_id=okta_user_id,
                )
                raise GatewayError("Okta refused the new passkey") from e
            logger.warning("passkey_replacement_resumed", idp_user_id=okta_user_id)

        removed: list[str] = []
        try:
            for factor in await self._client.list_webauthn_factors(okta_user_id):
                if factor.id == factor_id:
                    continue
                await self._client.delete_factor(okta_user_id, factor.id)
                removed.append(factor.credential_id or factor.id)
        except OktaError as e:
            # The new passkey is active; some old ones may remain. Never none.
            logger.error(
                "passkey_replacement_failed",
                stage="remove_old",
                error_type=type(e).__name__,
                status_code=e.status_code,
                idp_user_id=okta_user_id,
                removed_count=len(removed),
            )
            audit(
                "signin_passkeys_removed",
                email_fp=email_fp,
                result="partial",
                removed_credential_ids=removed,
            )
            raise GatewayError("the old passkeys could not all be removed") from e

        audit(
            "signin_passkeys_removed",
            email_fp=email_fp,
            result="ok",
            removed_credential_ids=removed,
        )
        logger.info(
            "passkey_replacement_completed",
            idp_user_id=okta_user_id,
            removed_count=len(removed),
            duration_ms=round((time.perf_counter() - started) * 1000),
        )
        return removed
