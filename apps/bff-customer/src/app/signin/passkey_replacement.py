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
choose "Not now". The owner is told by email and the removed credential ids go into the audit
event, because password plus emailed code is enough to trigger this.
"""

from __future__ import annotations

import asyncio
import base64
import os
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
from app.email.acs_client import send_notice_email
from app.logging import get_logger
from app.signin.audit import audit
from app.signin.gateway import GatewayError
from okta_client import OktaError, OktaOAuthTokenProvider, OktaUsersApiClient

logger = get_logger(__name__)

_PENDING = "PENDING_ACTIVATION"

# Told after the swap. `None` result means the notice could not be sent (logged, never raised).
NotifyOwner = Callable[[str], Awaitable[None]]


@dataclass(frozen=True)
class OktaAdminSettings:
    """The Okta service app (private_key_jwt) the BFF uses for the Management API.

    A different app from the customer sign-in app (OKTA_CLIENT_ID / OKTA_CLIENT_SECRET). The
    scope needed is `okta.users.manage`; keep it that narrow.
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


def load_admin_settings() -> OktaAdminSettings | None:
    """Read OKTA_ADMIN_*; None when not configured (the lost-passkey offer is then skipped)."""
    org_url = os.getenv("OKTA_ADMIN_ORG_URL", "").strip().rstrip("/")
    client_id = os.getenv("OKTA_ADMIN_CLIENT_ID", "").strip()
    private_key = os.getenv("OKTA_ADMIN_PRIVATE_KEY", "").strip().replace("\\n", "\n")
    if not (org_url and client_id and private_key):
        return None
    if not org_url.startswith("https://"):
        raise ValueError("OKTA_ADMIN_ORG_URL must be an https:// URL")
    scopes = tuple(s for s in os.getenv("OKTA_ADMIN_SCOPES", "okta.users.manage").split() if s)
    return OktaAdminSettings(
        org_url=org_url,
        client_id=client_id,
        private_key=private_key,
        key_id=os.getenv("OKTA_ADMIN_KEY_ID", "").strip() or None,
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
    )
    return OktaUsersApiClient.from_config(org_url=settings.org_url, token_provider=provider)


_NOTICE_SUBJECT = "A new passkey was added to your McKesson OnBoard account"
_NOTICE_BODY = (
    "A new passkey was set up on your account, and your earlier passkeys were removed. "
    "This happens when you sign in after losing the device that held your passkey.\n\n"
    "If this was you, no action is needed. If it was not, contact McKesson support right away."
)


async def notify_owner_by_email(email: str) -> None:
    """Tell the account owner their passkeys were replaced. Never raises: the swap is done."""
    outcome = await asyncio.to_thread(
        send_notice_email, recipient=email, subject=_NOTICE_SUBJECT, body=_NOTICE_BODY
    )
    if outcome == "failed":
        logger.warning("passkey_replacement_notice_failed")


def _b64(value: str) -> str:
    """base64url (what the browser sends) -> standard base64 with padding (what Okta takes)."""
    padded = value + "=" * (-len(value) % 4)
    return base64.b64encode(base64.urlsafe_b64decode(padded)).decode("ascii")


class PasskeyReplacer:
    def __init__(
        self,
        client: OktaUsersApiClient,
        notify_owner: NotifyOwner,
        *,
        rp_id: str | None = None,
    ) -> None:
        self._client = client
        self._notify_owner = notify_owner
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
        options = enrolment.creation_options
        if self._rp_id:
            options = {**options, "rp": {**(options.get("rp") or {}), "id": self._rp_id}}
        return enrolment.factor_id, options

    async def replace(
        self,
        okta_user_id: str,
        factor_id: str,
        credential: dict[str, Any],
        *,
        owner_email: str,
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
            logger.error(
                "passkey_replacement_failed",
                stage="activate",
                error_type=type(e).__name__,
                status_code=e.status_code,
                idp_user_id=okta_user_id,
            )
            raise GatewayError("Okta refused the new passkey") from e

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
        await self._notify_owner(owner_email)
        return removed
