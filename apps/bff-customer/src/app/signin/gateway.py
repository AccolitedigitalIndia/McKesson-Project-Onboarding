"""The seam between the sign-in screens and the identity provider.

The router drives the screens (email -> password or passkey -> emailed code;
activation: password -> passkey -> emailed code) and enforces their order.
Everything that talks to the identity provider sits behind `IdentityGateway`,
so the mock used today and the Okta Identity Engine (IDX) implementation the
backend team will add are interchangeable.

`state` is the gateway's own per-attempt data (for Okta IDX: the stateHandle,
the PKCE verifier and the interaction handle). The router stores it server-side
with the sign-in transaction and never sends it to the browser.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol


class IdentifyStatus(StrEnum):
    KNOWN = "known"  # an active account: ask for the password next
    UNKNOWN = "unknown"  # no account for this email
    LOCKED = "locked"  # the account exists but sign-in is paused
    NOT_ACTIVATED = "not_activated"  # invited but has not finished activation (3.16)


class PasswordStatus(StrEnum):
    OK = "ok"  # correct; the email code has been sent
    INVALID = "invalid"
    LOCKED = "locked"  # this attempt (or an earlier one) locked the account


class OtpStatus(StrEnum):
    OK = "ok"
    INVALID = "invalid"
    EXPIRED = "expired"  # the code (or the whole attempt) timed out at the provider


@dataclass
class IdentifyResult:
    status: IdentifyStatus
    state: dict[str, Any] = field(default_factory=dict)
    # Whether this account can sign in with a passkey (3.3).
    has_passkey: bool = False


@dataclass
class PasswordResult:
    status: PasswordStatus
    state: dict[str, Any] = field(default_factory=dict)


@dataclass
class SignedInIdentity:
    """Who signed in, plus the provider tokens kept in the server-side session."""

    sub: str
    email: str
    name: str = ""
    groups: list[str] = field(default_factory=list)
    org_id: str = ""
    idp_user_id: str = ""
    access_token: str = field(default="", repr=False)
    refresh_token: str | None = field(default=None, repr=False)
    expires_in: int = 3600


@dataclass
class OtpResult:
    status: OtpStatus
    identity: SignedInIdentity | None = None
    state: dict[str, Any] = field(default_factory=dict)


class ActivationStatus(StrEnum):
    VALID = "valid"  # an invitation that can be activated: verify the email next
    EXPIRED = "expired"  # 2.5
    INVALID = "invalid"  # unknown or already used token (shown as 2.5 too)
    EXISTING_ACCOUNT = "existing_account"  # 2.2b: already has a McKesson account


@dataclass
class ActivationStart:
    status: ActivationStatus
    email: str = ""
    name: str = ""
    customer_name: str = ""
    state: dict[str, Any] = field(default_factory=dict)


class RecoveryTokenStatus(StrEnum):
    VALID = "valid"
    EXPIRED = "expired"  # 3.9 (also used for unknown or used tokens)


@dataclass
class RecoveryCheck:
    status: RecoveryTokenStatus
    email: str = ""
    state: dict[str, Any] = field(default_factory=dict)


@dataclass
class PasswordSetResult:
    ok: bool
    # Which policy rules failed (keys of PASSWORD_RULES), when not ok.
    failed_rules: list[str] = field(default_factory=list)
    state: dict[str, Any] = field(default_factory=dict)
    # Recovery only: the link expired or was already used (3.9).
    expired: bool = False
    # Recovery only: the user whose sessions must end after the reset.
    sub: str = ""


@dataclass
class PasskeyOptions:
    """WebAuthn options for the browser, JSON-safe (binary values base64url)."""

    options: dict[str, Any]
    state: dict[str, Any] = field(default_factory=dict)


class GatewayError(RuntimeError):
    """The provider failed in a way the user cannot fix (outage, bad config)."""


class IdentityGateway(Protocol):
    """One customer sign-in attempt, step by step.

    Each call receives the `state` returned by the previous step and returns
    the next one. Implementations must never log passwords, codes or tokens.
    """

    name: str

    async def identify(self, email: str) -> IdentifyResult: ...

    async def verify_password(self, state: dict[str, Any], password: str) -> PasswordResult:
        """Check the password. On OK the provider must also send the email code."""
        ...

    async def resend_code(self, state: dict[str, Any]) -> dict[str, Any]:
        """Send a fresh email code. Returns the updated state."""
        ...

    async def verify_code(self, state: dict[str, Any], code: str) -> OtpResult: ...

    # --- passkey sign-in (3.3) ------------------------------------------------

    async def passkey_signin_options(self, state: dict[str, Any]) -> PasskeyOptions:
        """WebAuthn request options (challenge) for this account's passkeys."""
        ...

    async def verify_passkey_signin(
        self, state: dict[str, Any], credential: dict[str, Any]
    ) -> OtpResult:
        """Verify the browser's assertion (the first factor). On OK the provider
        must also send the email code, as after a password; no identity yet:
        verify_code signs the user in."""
        ...

    # --- lost or unavailable passkey (3.11 / 3.12) -----------------------------

    async def passkey_replacement_options(self, state: dict[str, Any]) -> PasskeyOptions:
        """3.12: WebAuthn creation options for a new passkey. Only after both factors
        (password and emailed code) passed in this attempt; must refuse otherwise."""
        ...

    async def replace_passkey(self, state: dict[str, Any], credential: dict[str, Any]) -> OtpResult:
        """3.12: check the new passkey and save it, removing every other passkey on the
        account (the lost one can no longer sign in). Status only, no identity: the
        identity came with the code.

        Order for a real provider (Okta enrols and removes in separate calls, so this
        cannot be atomic): enrol the new passkey first, then remove the others. A failure
        before the enrolment changes nothing. A failure after it leaves the account with
        both the new and the old passkeys, never with none; the gateway reports that as
        not OK (the route answers `passkey_failed` and logs the stage at error level), and
        the customer can retry or choose "Not now". The mock does it in one step.

        Removing every other passkey is a security-sensitive change that password plus
        emailed code is enough to trigger (3.11). Before a real gateway ships, the owner
        must be told (our services send no email: Okta's authenticator-reset notification does it,
        so it must be enabled in the org)
        and the removed credential ids go into the audit event."""
        ...

    async def resend_invitation(self, state: dict[str, Any]) -> None:
        """3.16 "Resend my invitation"."""
        ...

    # --- invitation and activation (2.x) --------------------------------------

    async def start_activation(self, token: str) -> ActivationStart:
        """Check the invitation link. Sends nothing: the code goes out on Continue."""
        ...

    async def resend_activation_code(self, state: dict[str, Any]) -> dict[str, Any]:
        """2.9 "Resend code": email the code again. Returns the updated state."""
        ...

    async def revoke_invitation(self, state: dict[str, Any]) -> None:
        """2.4: disable the invitation link after too many wrong codes, so
        reopening it cannot buy more guesses. Only a new invitation helps."""
        ...

    async def passkey_registration_options(self, state: dict[str, Any]) -> PasskeyOptions:
        """2.7: WebAuthn creation options for the new passkey."""
        ...

    async def register_passkey(
        self, state: dict[str, Any], credential: dict[str, Any]
    ) -> OtpResult:
        """2.7 (step 2 of 3, after the password): check the new passkey and hold
        it next to the held password (in the returned state), then email the
        code. OK means "held", with no identity: nothing is saved to the account
        until verify_mfa_enrollment accepts the code. Not OK must keep the held
        password, so the customer can retry or skip the passkey.

        Activation calls (register_passkey, set_initial_password,
        verify_mfa_enrollment) must refuse an account that is no longer
        pending: a second, stale activation attempt must not change it."""
        ...

    async def set_initial_password(self, state: dict[str, Any], password: str) -> PasswordSetResult:
        """2.8 (step 1 of 3): check the password against the policy and hold it.
        No code yet: the passkey comes next. Nothing is saved until
        verify_mfa_enrollment."""
        ...

    async def skip_passkey(self, state: dict[str, Any]) -> dict[str, Any]:
        """2.10: this device cannot create a passkey (or creating one failed):
        go on with the held password only and email the code. Returns the
        updated state."""
        ...

    async def verify_mfa_enrollment(self, state: dict[str, Any], code: str) -> OtpResult:
        """2.9 (step 3 of 3): the emailed code proves the invited inbox. OK saves
        the held password and passkey (if any) and the email second step,
        finishes activation and signs the user in."""
        ...

    # --- password recovery (3.6 to 3.10) --------------------------------------

    async def start_recovery(self, email: str) -> None:
        """3.6: email a reset link if the account exists. Never reveal whether it does."""
        ...

    async def check_recovery_token(self, token: str) -> RecoveryCheck: ...

    async def reset_password(self, state: dict[str, Any], password: str) -> PasswordSetResult:
        """3.8: set the new password (and unlock the account)."""
        ...
