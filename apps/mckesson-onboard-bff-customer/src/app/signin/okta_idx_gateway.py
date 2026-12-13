"""PLACEHOLDER: Okta Identity Engine (IDX) implementation of IdentityGateway.

Not implemented yet. Selecting SIGNIN_GATEWAY=okta makes the custom sign-in
endpoints answer with the 3.14 failure screen (and a reference code) until the
backend team fills this in. The Okta-hosted redirect login (/auth/login) keeps
working independently.

Prerequisites an Okta admin must enable first (see docs/okta-setup.md):
  * The customer org's app integration has the **Interaction Code** grant type.
  * The org's authorization server policy rule allows the Interaction Code grant.
  * The app's authentication policy requires Password or Passkey, then Email
    (see docs/okta-setup.md "Authentication policy").

Suggested call sequence (Okta IDX API; there is no official Python SDK, so
call it over HTTPS with httpx from this class):

  identify(email)
    1. POST {issuer}/v1/interact  (client_id, scope, PKCE challenge, state,
       redirect_uri) -> interaction_handle
    2. POST {org}/idp/idx/introspect (interactionHandle) -> stateHandle
    3. POST {org}/idp/idx/identify (identifier=email, stateHandle)
       - remediation "challenge-authenticator" for the password -> KNOWN
       - error "E0000004"/"unknown user" -> UNKNOWN (only when the org does not
         use user-enumeration prevention)
       - messages about a locked account -> LOCKED
    Keep {interaction_handle, stateHandle, code_verifier} in the returned state.

  verify_password(state, password)
    4. POST {org}/idp/idx/challenge/answer (credentials.passcode=password)
       - next remediation "select-authenticator-authenticate" / "challenge-
         authenticator" for the Email authenticator -> select Email and let
         Okta send the code -> OK
       - error "password is incorrect" -> INVALID
       - locked -> LOCKED

  resend_code(state)
    5. POST the "resend" action href from the last IDX response.

  verify_code(state, code)
    6. POST {org}/idp/idx/challenge/answer (credentials.passcode=code)
       - success: response has successWithInteractionCode -> interaction_code
    7. POST {issuer}/v1/token (grant_type=interaction_code, interaction_code,
       code_verifier, client credentials) -> tokens
    8. Verify the ID token with auth_core.oidc.verify_oidc_token (issuer,
       audience=client_id, nonce) and build a SignedInIdentity from its claims
       with auth_core.oidc.auth_context_from_claims.

Phase 3 (activation, passkeys, recovery), same IDX conversation style:

  passkey_signin_options / verify_passkey_signin
    After identify, select the WebAuthn authenticator ("select-authenticator-
    authenticate", key "webauthn"). Okta's response carries challengeData
    (challenge, userVerification, extensions) and the allowed credential ids:
    return them as PasskeyOptions. Post the browser's assertion
    (clientData, authenticatorData, signatureData) to challenge/answer.
    The passkey is the first factor only: Okta must then ask for the Email
    authenticator (select it, let Okta send the code) and verify_code finishes,
    exactly as after the password.

  start_activation(token)
    POST {org}/idp/idx/introspect with the activation token from the invitation
    link (or /v1/interact with activation_token). Expired or used tokens come
    back as an error -> EXPIRED/INVALID. Nothing is enrolled yet.

  passkey_registration_options / register_passkey / skip_passkey
    After the password (step 1 of 3): "select-authenticator-enroll" with key
    "webauthn"; Okta returns activationData (the
    PublicKeyCredentialCreationOptions). Post the attestation (clientData,
    attestation) to challenge/answer. skip_passkey (the device cannot create
    one) selects the Email authenticator instead, which needs the passkey to be
    optional in the enrollment policy.
    The app asks for the emailed code (2.9, step 3 of 3) after the password and
    passkey, and expects nothing saved before it checks out. Okta's IDX enrolls each
    authenticator as it is answered, so the flow there must enroll the Email
    authenticator (and verify its code) before the password and passkey are
    committed, or keep the user pending until it is. See OKTA-CR-003.

  set_initial_password / verify_mfa_enrollment
    Enroll the Password authenticator (credentials.passcode), then the passkey
    (above), then the Email authenticator last; a successful finish returns an
    interaction code -> token exchange, as in verify_code.

  resend_invitation
    Okta admin API: POST /api/v1/users/{id}/lifecycle/reactivate?sendEmail=true
    (needs an API token with user-management scope; server side only).

  start_recovery / check_recovery_token / reset_password
    NOT USED under SIGNIN_TRANSPORT=okta_js: there the browser runs Okta's recovery and
    the BFF only opens and closes the attempt (okta_js_recovery_router.py). Only the
    SIGNIN_TRANSPORT=gateway (link) flow would call these.
    IDX "recover" remediation (or POST /api/v1/authn/recovery/password with
    factorType EMAIL), introspect with the recovery token, then
    "reset-authenticator" with the new password. Always answer 3.7 whether
    or not the account exists.

  The email templates Okta sends (invitation, reset, MFA setup) are in
  docs/okta-email-templates/.

Configuration it will need comes from the same OKTA_* variables as the
hosted login (see apps/mckesson-onboard-bff-customer/.env.local); nothing here may be
hard-coded.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from app.signin.audit import email_fingerprint
from app.signin.gateway import (
    ActivationStart,
    GatewayError,
    IdentifyResult,
    OtpResult,
    OtpStatus,
    PasskeyOptions,
    PasswordResult,
    PasswordSetResult,
    RecoveryCheck,
)

if TYPE_CHECKING:
    from app.signin.passkey_replacement import PasskeyReplacer


class OktaIdxNotImplementedError(NotImplementedError):
    """Raised by every method until the IDX calls are written."""

    def __init__(self, step: str) -> None:
        super().__init__(f"Okta IDX gateway step '{step}' is not implemented yet")


class OktaIdxGateway:
    name = "okta"

    def __init__(self, passkey_replacer: PasskeyReplacer | None = None) -> None:
        # Only the lost-passkey replacement (3.12) is implemented, through the Management API.
        # None (OKTA_ADMIN_* not set) leaves it unimplemented: the sign-in then skips the offer.
        self._passkey_replacer = passkey_replacer

    @property
    def can_replace_passkey(self) -> bool:
        return self._passkey_replacer is not None

    async def identify(self, email: str) -> IdentifyResult:
        raise OktaIdxNotImplementedError("identify")

    async def verify_password(self, state: dict[str, Any], password: str) -> PasswordResult:
        raise OktaIdxNotImplementedError("verify_password")

    async def resend_code(self, state: dict[str, Any]) -> dict[str, Any]:
        raise OktaIdxNotImplementedError("resend_code")

    async def verify_code(self, state: dict[str, Any], code: str) -> OtpResult:
        raise OktaIdxNotImplementedError("verify_code")

    async def passkey_signin_options(self, state: dict[str, Any]) -> PasskeyOptions:
        raise OktaIdxNotImplementedError("passkey_signin_options")

    async def verify_passkey_signin(
        self, state: dict[str, Any], credential: dict[str, Any]
    ) -> OtpResult:
        raise OktaIdxNotImplementedError("verify_passkey_signin")

    async def passkey_replacement_options(self, state: dict[str, Any]) -> PasskeyOptions:
        """3.12: start a pending passkey for the user held in `state` (set by the sign-in
        route only after both factors passed) and return the browser's creation options."""
        if self._passkey_replacer is None:
            raise OktaIdxNotImplementedError("passkey_replacement_options")
        user_id = str(state.get("okta_user_id") or "")
        if not user_id:
            raise GatewayError("passkey replacement before both factors")
        factor_id, options = await self._passkey_replacer.start(user_id)
        return PasskeyOptions(options=options, state={**state, "factor_id": factor_id})

    async def replace_passkey(self, state: dict[str, Any], credential: dict[str, Any]) -> OtpResult:
        """3.12: activate the new passkey, then remove every other one (see passkey_replacement)."""
        if self._passkey_replacer is None:
            raise OktaIdxNotImplementedError("replace_passkey")
        user_id = str(state.get("okta_user_id") or "")
        factor_id = str(state.get("factor_id") or "")
        email = str(state.get("email") or "")
        if not (user_id and factor_id and email):
            # No options were requested first (or no attempt): nothing to activate.
            return OtpResult(status=OtpStatus.INVALID, state=state)
        await self._passkey_replacer.replace(
            user_id,
            factor_id,
            credential,
            email_fp=email_fingerprint(email),
        )
        # The pending passkey is spent; a retry asks for fresh options.
        return OtpResult(status=OtpStatus.OK, state={**state, "factor_id": ""})

    async def resend_invitation(self, state: dict[str, Any]) -> None:
        raise OktaIdxNotImplementedError("resend_invitation")

    async def start_activation(self, token: str) -> ActivationStart:
        raise OktaIdxNotImplementedError("start_activation")

    async def resend_activation_code(self, state: dict[str, Any]) -> dict[str, Any]:
        raise OktaIdxNotImplementedError("resend_activation_code")

    async def revoke_invitation(self, state: dict[str, Any]) -> None:
        # Okta admin API: deactivate the pending activation token (e.g.
        # POST /api/v1/users/{id}/lifecycle/deactivate then reactivate on the
        # next "Request a new invitation"). Server side only.
        raise OktaIdxNotImplementedError("revoke_invitation")

    async def passkey_registration_options(self, state: dict[str, Any]) -> PasskeyOptions:
        raise OktaIdxNotImplementedError("passkey_registration_options")

    async def register_passkey(
        self, state: dict[str, Any], credential: dict[str, Any]
    ) -> OtpResult:
        raise OktaIdxNotImplementedError("register_passkey")

    async def set_initial_password(self, state: dict[str, Any], password: str) -> PasswordSetResult:
        raise OktaIdxNotImplementedError("set_initial_password")

    async def skip_passkey(self, state: dict[str, Any]) -> dict[str, Any]:
        raise OktaIdxNotImplementedError("skip_passkey")

    async def verify_mfa_enrollment(self, state: dict[str, Any], code: str) -> OtpResult:
        raise OktaIdxNotImplementedError("verify_mfa_enrollment")

    async def start_recovery(self, email: str) -> None:
        raise OktaIdxNotImplementedError("start_recovery")

    async def check_recovery_token(self, token: str) -> RecoveryCheck:
        raise OktaIdxNotImplementedError("check_recovery_token")

    async def reset_password(self, state: dict[str, Any], password: str) -> PasswordSetResult:
        raise OktaIdxNotImplementedError("reset_password")
