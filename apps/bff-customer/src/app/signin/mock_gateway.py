"""Local-dev IdentityGateway: test identities from a fixture, no network calls.

Behaves like the Okta policy we are asking for (password or passkey first, then
an email code; activation sets up a password, then a passkey, then the email
code) so the screens and the order rules can be built and tested before the
Interaction Code grant is enabled. Refused outside
local/development.

No email is sent: the "sent" code is MOCK_SIGNIN_CODE, and links that an email
would carry (invitation, password reset) come back as a DevLink for the screen
to show. Codes, passwords and links are never logged.

Passkeys: real browser WebAuthn ceremonies, but the mock only checks the
challenge, origin and type in clientDataJSON and the credential id. It does
NOT verify signatures or attestation; Okta does that for real.
"""

from __future__ import annotations

import base64
import hmac
import json
import os
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlparse

from app.auth import is_development_env
from app.signin.gateway import (
    ActivationStart,
    ActivationStatus,
    DevLink,
    GatewayError,
    IdentifyResult,
    IdentifyStatus,
    OtpResult,
    OtpStatus,
    PasskeyOptions,
    PasswordResult,
    PasswordSetResult,
    PasswordStatus,
    RecoveryCheck,
    RecoveryTokenStatus,
    SignedInIdentity,
)
from app.signin.password_policy import failed_rules
from auth_core.session_login import ConfigError

_FIXTURE = Path(__file__).with_name("mock_identities.json")
# Optional, git-ignored: a developer's own test identities (e.g. their work
# email), so personal addresses never land in the shared fixture or history.
# Same shape as mock_identities.json; entries are added to it.
_LOCAL_FIXTURE = Path(__file__).with_name("mock_identities.local.json")

RESET_TOKEN_TTL_SECONDS = 3600


@dataclass
class _MockUser:
    email: str
    name: str
    locked: bool
    pending: bool = False
    customer_name: str = ""
    invite_token: str = ""
    invite_expired: bool = False
    password: str | None = None  # None: the shared MOCK_SIGNIN_PASSWORD
    passkeys: set[str] = field(default_factory=set)  # credential ids
    failed_passwords: int = 0

    @property
    def sub(self) -> str:
        # Same rule as /auth/mock-token, so demo@example.com -> user-demo.
        return f"user-{self.email.split('@')[0]}"


def _equal(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _load_entries(
    fixture: Path = _FIXTURE, local_fixture: Path | None = _LOCAL_FIXTURE
) -> list[Any]:
    entries = list(json.loads(fixture.read_text(encoding="utf-8"))["users"])
    if local_fixture is not None and local_fixture.is_file():
        entries += json.loads(local_fixture.read_text(encoding="utf-8")).get("users", [])
    return entries


def mock_links_enabled() -> bool:
    """LOCAL DEV ONLY: mock identities stand in for customer links (no database)."""
    return is_development_env() and os.getenv("SIGNIN_GATEWAY", "").lower() == "mock"


def mock_customer_code(email: str) -> str | None:
    """LOCAL DEV ONLY: the fixture customer a mock identity belongs to.

    Lets /me link a mock-signed-in customer without a database. Returns None
    unless SIGNIN_GATEWAY=mock in local/development.
    """
    if not mock_links_enabled():
        return None
    for entry in _load_entries():
        if str(entry.get("email", "")).lower() == email.lower():
            code = entry.get("customerId")
            return str(code) if code else None
    return None


def _customer_name(code: str | None) -> str:
    if not code:
        return ""
    from app.data import customers_store

    customer = customers_store.get(code)
    return customer.business_info.legal_name if customer else ""


class MockGateway:
    name = "mock"

    def __init__(
        self,
        *,
        password: str,
        code: str,
        lockout_threshold: int = 5,
        web_origin: str = "http://localhost:5173",
        rp_id: str | None = None,
        fixture: Path = _FIXTURE,
        local_fixture: Path | None = _LOCAL_FIXTURE,
    ) -> None:
        if not password or not code:
            raise ConfigError("MOCK_SIGNIN_PASSWORD and MOCK_SIGNIN_CODE are required")
        self._password = password
        self._code = code
        self._lockout_threshold = max(1, lockout_threshold)
        self._web_origin = web_origin.rstrip("/")
        self._rp_id = rp_id or (urlparse(self._web_origin).hostname or "localhost")
        self._users: dict[str, _MockUser] = {}
        for u in _load_entries(fixture, local_fixture):
            email = str(u["email"]).lower()
            self._users[email] = _MockUser(
                email=email,
                name=u.get("name", ""),
                locked=u.get("status") == "LOCKED_OUT",
                pending=u.get("status") == "PENDING",
                customer_name=_customer_name(u.get("customerId")),
                invite_token=str(u.get("inviteToken", "")),
                invite_expired=bool(u.get("inviteExpired", False)),
            )
        # reset token -> (email, expires_at)
        self._reset_tokens: dict[str, tuple[str, float]] = {}

    @classmethod
    def from_env(cls) -> MockGateway:
        if not is_development_env():
            raise ConfigError("The mock sign-in gateway is only allowed in local/development")
        from auth_core.session_login.settings import is_local_origin

        origin = os.getenv("WEB_ORIGIN", "http://localhost:5173")
        if not is_local_origin(origin):
            # The mock signs people in with no real check: a developer's machine only.
            raise ConfigError("The mock sign-in gateway needs a localhost WEB_ORIGIN")
        return cls(
            password=os.getenv("MOCK_SIGNIN_PASSWORD", ""),
            code=os.getenv("MOCK_SIGNIN_CODE", ""),
            lockout_threshold=int(os.getenv("MOCK_SIGNIN_LOCKOUT_THRESHOLD", "5")),
            web_origin=os.getenv("WEB_ORIGIN", "http://localhost:5173"),
            rp_id=os.getenv("WEBAUTHN_RP_ID") or None,
        )

    # --- helpers ---------------------------------------------------------------

    def _user(self, state: dict[str, Any]) -> _MockUser | None:
        return self._users.get(str(state.get("email", "")))

    def _identity(self, user: _MockUser) -> SignedInIdentity:
        return SignedInIdentity(
            sub=user.sub,
            email=user.email,
            name=user.name,
            groups=["onboarding:user"],
            org_id="org-mock-001",
            access_token=f"mock-{secrets.token_urlsafe(24)}",
            refresh_token=None,
            # Long enough that the session's own idle/absolute limits apply
            # first; there is no refresh token to renew a mock session.
            expires_in=int(os.getenv("SESSION_ABSOLUTE_SECONDS", "28800")),
        )

    def _dev_link(self, path: str, token: str) -> DevLink:
        return DevLink(f"{self._web_origin}{path}?{urlencode({'token': token})}")

    def _check_client_data(self, credential: dict[str, Any], challenge: str, kind: str) -> bool:
        """Mock-level WebAuthn check: challenge, origin and ceremony type only."""
        try:
            response = credential["response"]
            data = json.loads(_b64url_decode(str(response["clientDataJSON"])))
        except (KeyError, TypeError, ValueError):
            return False
        return (
            data.get("type") == kind
            and hmac.compare_digest(str(data.get("challenge", "")), challenge)
            and data.get("origin") == self._web_origin
        )

    # --- sign-in ---------------------------------------------------------------

    async def identify(self, email: str) -> IdentifyResult:
        user = self._users.get(email.lower())
        if user is None:
            return IdentifyResult(IdentifyStatus.UNKNOWN, {"email": email.lower()})
        if user.pending:
            return IdentifyResult(IdentifyStatus.NOT_ACTIVATED, {"email": user.email})
        status = IdentifyStatus.LOCKED if user.locked else IdentifyStatus.KNOWN
        return IdentifyResult(status, {"email": user.email}, has_passkey=bool(user.passkeys))

    async def verify_password(self, state: dict[str, Any], password: str) -> PasswordResult:
        user = self._user(state)
        expected = (user.password if user and user.password else None) or self._password
        # Compare even for unknown users so both paths do the same work.
        correct = _equal(password, expected)
        if user is None or user.pending:
            return PasswordResult(PasswordStatus.INVALID, state)
        if user.locked:
            return PasswordResult(PasswordStatus.LOCKED, state)
        if not correct:
            user.failed_passwords += 1
            if user.failed_passwords >= self._lockout_threshold:
                user.locked = True
                return PasswordResult(PasswordStatus.LOCKED, state)
            return PasswordResult(PasswordStatus.INVALID, state)
        user.failed_passwords = 0
        return PasswordResult(PasswordStatus.OK, {**state, "first_factor_ok": True})

    async def resend_code(self, state: dict[str, Any]) -> dict[str, Any]:
        return state  # the mock code never changes

    async def verify_code(self, state: dict[str, Any], code: str) -> OtpResult:
        user = self._user(state)
        if user is None or not state.get("first_factor_ok"):
            # The router enforces the order too; this is defence in depth.
            return OtpResult(OtpStatus.INVALID, state=state)
        if not _equal(code, self._code):
            return OtpResult(OtpStatus.INVALID, state=state)
        # Both factors passed: only now may a lost passkey be replaced (3.12).
        return OtpResult(
            OtpStatus.OK, identity=self._identity(user), state={**state, "signed_in": True}
        )

    async def passkey_signin_options(self, state: dict[str, Any]) -> PasskeyOptions:
        user = self._user(state)
        challenge = _b64url(secrets.token_bytes(32))
        allow = sorted(user.passkeys) if user else []
        return PasskeyOptions(
            options={
                "challenge": challenge,
                "rpId": self._rp_id,
                "allowCredentials": [{"type": "public-key", "id": c} for c in allow],
                "userVerification": "required",
                "timeout": 60000,
            },
            state={**state, "passkey_challenge": challenge},
        )

    async def verify_passkey_signin(
        self, state: dict[str, Any], credential: dict[str, Any]
    ) -> OtpResult:
        user = self._user(state)
        challenge = str(state.get("passkey_challenge", ""))
        cred_id = str(credential.get("id", ""))
        spent = {k: v for k, v in state.items() if k != "passkey_challenge"}  # single use
        if (
            user is None
            or user.locked
            or user.pending
            or not challenge
            or cred_id not in user.passkeys
            or not self._check_client_data(credential, challenge, "webauthn.get")
        ):
            if user is not None and not user.pending:
                # Failed passkeys count toward the same lockout as passwords.
                user.failed_passwords += 1
                if user.failed_passwords >= self._lockout_threshold:
                    user.locked = True
            return OtpResult(OtpStatus.INVALID, state=spent)
        user.failed_passwords = 0
        # The first factor: the "emailed" code comes next (verify_code).
        return OtpResult(OtpStatus.OK, state={**spent, "first_factor_ok": True})

    # --- lost or unavailable passkey -------------------------------------------

    async def passkey_replacement_options(self, state: dict[str, Any]) -> PasskeyOptions:
        user = self._user(state)
        if user is None or not state.get("signed_in"):
            raise GatewayError("passkey replacement before both factors")
        options = await self.passkey_registration_options(state)
        # No excludeCredentials: the old passkey may still be on this device (for example
        # a phone that was only out of reach), and the new one replaces it anyway.
        options.options["excludeCredentials"] = []
        return options

    async def replace_passkey(self, state: dict[str, Any], credential: dict[str, Any]) -> OtpResult:
        user = self._user(state)
        challenge = str(state.get("passkey_challenge", ""))
        cred_id = str(credential.get("id", ""))
        spent = {k: v for k, v in state.items() if k != "passkey_challenge"}  # single use
        if (
            user is None
            or user.pending
            or not state.get("signed_in")
            or not challenge
            or not cred_id
            or not self._check_client_data(credential, challenge, "webauthn.create")
        ):
            return OtpResult(OtpStatus.INVALID, state=spent)
        user.passkeys = {cred_id}  # the new passkey replaces every old one
        return OtpResult(OtpStatus.OK, state=spent)

    async def resend_invitation(self, state: dict[str, Any]) -> DevLink | None:
        user = self._user(state)
        if user is None or not user.pending:
            return None  # nothing to resend; the response looks the same
        user.invite_token = f"dev-invite-{secrets.token_urlsafe(12)}"
        user.invite_expired = False
        return self._dev_link("/activate", user.invite_token)

    # --- activation ------------------------------------------------------------

    def _by_invite(self, token: str) -> _MockUser | None:
        for user in self._users.values():
            if user.invite_token and _equal(user.invite_token, token):
                return user
        return None

    async def start_activation(self, token: str) -> ActivationStart:
        user = self._by_invite(token)
        if user is None:
            return ActivationStart(ActivationStatus.INVALID)
        if not user.pending:
            return ActivationStart(
                ActivationStatus.EXISTING_ACCOUNT, email=user.email, name=user.name
            )
        if user.invite_expired:
            return ActivationStart(ActivationStatus.EXPIRED, email=user.email)
        return ActivationStart(
            ActivationStatus.VALID,
            email=user.email,
            name=user.name,
            customer_name=user.customer_name,
            state={"email": user.email},
        )

    async def resend_activation_code(self, state: dict[str, Any]) -> dict[str, Any]:
        return state

    async def revoke_invitation(self, state: dict[str, Any]) -> None:
        user = self._user(state)
        if user is not None and user.pending:
            user.invite_token = ""  # the link no longer works

    async def passkey_registration_options(self, state: dict[str, Any]) -> PasskeyOptions:
        user = self._user(state)
        challenge = _b64url(secrets.token_bytes(32))
        email = user.email if user else str(state.get("email", ""))
        return PasskeyOptions(
            options={
                "challenge": challenge,
                "rp": {"id": self._rp_id, "name": "McKesson OnBoard"},
                "user": {
                    "id": _b64url((user.sub if user else email).encode("utf-8")),
                    "name": email,
                    "displayName": (user.name if user else "") or email,
                },
                "pubKeyCredParams": [
                    {"type": "public-key", "alg": -7},
                    {"type": "public-key", "alg": -257},
                ],
                "authenticatorSelection": {
                    "residentKey": "preferred",
                    "userVerification": "required",
                },
                "excludeCredentials": [
                    {"type": "public-key", "id": c} for c in sorted(user.passkeys if user else [])
                ],
                "attestation": "none",
                "timeout": 60000,
            },
            state={**state, "passkey_challenge": challenge},
        )

    async def register_passkey(
        self, state: dict[str, Any], credential: dict[str, Any]
    ) -> OtpResult:
        user = self._user(state)
        challenge = str(state.get("passkey_challenge", ""))
        cred_id = str(credential.get("id", ""))
        if (
            user is None
            or not user.pending
            or not challenge
            or not cred_id
            or not self._check_client_data(credential, challenge, "webauthn.create")
        ):
            # The challenge is spent; the held password stays for a retry or a skip.
            spent = {k: v for k, v in state.items() if k != "passkey_challenge"}
            return OtpResult(OtpStatus.INVALID, state=spent)
        # Held next to the password until the emailed code checks out
        # (verify_mfa_enrollment).
        held = {k: v for k, v in state.items() if k != "passkey_challenge"}
        return OtpResult(OtpStatus.OK, state={**held, "held_passkey": cred_id})

    async def set_initial_password(self, state: dict[str, Any], password: str) -> PasswordSetResult:
        user = self._user(state)
        failed = failed_rules(password)
        if user is None or not user.pending:
            return PasswordSetResult(False, failed_rules=["invalid"], state=state)
        if failed:
            return PasswordSetResult(False, failed_rules=failed, state=state)
        # Held until the emailed code checks out (verify_mfa_enrollment). The
        # state stays on the server, in the attempt; it is never sent out.
        return PasswordSetResult(True, state={**state, "held_password": password})

    async def skip_passkey(self, state: dict[str, Any]) -> dict[str, Any]:
        # No passkey: drop any pending challenge; the "emailed" code is MOCK_SIGNIN_CODE.
        return {k: v for k, v in state.items() if k not in ("passkey_challenge", "held_passkey")}

    async def verify_mfa_enrollment(self, state: dict[str, Any], code: str) -> OtpResult:
        user = self._user(state)
        held_password = state.get("held_password")
        held_passkey = state.get("held_passkey")
        if (
            user is None
            or not user.pending
            or not held_password  # the password is step 1 of 3, never skipped
            or not _equal(code, self._code)
        ):
            return OtpResult(OtpStatus.INVALID, state=state)
        # The inbox is proven: save what was held and finish activation.
        user.password = str(held_password)
        if held_passkey:
            user.passkeys.add(str(held_passkey))
        user.pending = False
        user.invite_token = ""
        clean = {k: v for k, v in state.items() if k not in ("held_password", "held_passkey")}
        return OtpResult(OtpStatus.OK, identity=self._identity(user), state=clean)

    # --- recovery --------------------------------------------------------------

    async def start_recovery(self, email: str) -> DevLink | None:
        now = time.time()
        for token in [t for t, (_, exp) in self._reset_tokens.items() if exp < now]:
            del self._reset_tokens[token]
        user = self._users.get(email.lower())
        # Pending accounts cannot reset (3.16: "available once your account is active").
        if user is None or user.pending:
            return None
        # A new link replaces any earlier ones for this account.
        for old in [t for t, (email, _) in self._reset_tokens.items() if email == user.email]:
            del self._reset_tokens[old]
        token = secrets.token_urlsafe(24)
        self._reset_tokens[token] = (user.email, now + RESET_TOKEN_TTL_SECONDS)
        return self._dev_link("/reset-password", token)

    async def check_recovery_token(self, token: str) -> RecoveryCheck:
        entry = self._reset_tokens.get(token)
        if entry is None or entry[1] < time.time():
            return RecoveryCheck(RecoveryTokenStatus.EXPIRED)
        email = entry[0]
        return RecoveryCheck(
            RecoveryTokenStatus.VALID, email=email, state={"email": email, "reset_token": token}
        )

    async def reset_password(self, state: dict[str, Any], password: str) -> PasswordSetResult:
        token = str(state.get("reset_token", ""))
        entry = self._reset_tokens.get(token)
        user = self._user(state)
        failed = failed_rules(password)
        if entry is None or entry[1] < time.time() or user is None:
            return PasswordSetResult(False, state=state, expired=True)
        if failed:
            return PasswordSetResult(False, failed_rules=failed, state=state)
        del self._reset_tokens[token]  # single use
        user.password = password
        user.locked = False  # a reset unlocks the account, as Okta does
        user.failed_passwords = 0
        return PasswordSetResult(True, state=state, sub=user.sub)
