"""The session backend that keeps sessions in `onboard.user_session` through `session-core`.

Rules this module holds to (spec: docs/superpowers/specs, ADR-0006):

* **The Okta access token is read once at sign-in and never stored.** Only the Okta refresh token
  is kept, encrypted, and only for internal users (it is what lets their roles be re-read without
  a redirect). Nothing here logs a token, an email or a group list.
* **Every operation owns one short transaction that commits before any exception is raised.** A
  dependency that raised `HTTPException` would skip a commit-after-yield and lose the deletion
  that `authenticate` just made, so refusals are recorded as values inside the transaction and
  raised after it has closed.
* **No transaction is open across the Okta call** (it can take seconds, and `replace_for_user`
  locks the user row).
* **Fail closed.** A store, key or Okta-network problem is 503, never an allow.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx
from auth_core.oidc import AuthContext
from auth_core.session_login import REFUSED_NO_ROLE, LoginRefused, TokenSet, revoke_token
from auth_core.session_login.dpop import DPoPKey
from auth_core.session_login.settings import Settings
from fastapi import HTTPException
from mckesson_db.constants import UserType
from mckesson_logging import get_logger
from session_core.errors import (
    AuthConfigError,
    InvalidOktaToken,
    NoRole,
    NotActive,
    NoTenant,
    OktaUnavailable,
    SessionInvalid,
    TooManyTenants,
)
from session_core.okta import OktaClaims, OktaTokenReader
from session_core.permissions import DbPermissionStore
from session_core.policy import SessionPolicy
from session_core.sessions import (
    DbSessionStore,
    SessionService,
    SessionView,
    hash_secret,
    session_problem,
)
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from session_login.password_login import ISSUER as LOCAL_ISSUER
from session_login.password_login import (
    CheckBusy,
    CredentialStatus,
    check_credentials,
    check_slot,
    credential_status,
    setup_password,
)
from session_login.user_lookup import (
    UserIdentity,
    find_login_user,
    identity_for,
    is_linked,
    record_login,
)

log = get_logger(__name__)

ServiceFactory = Callable[[AsyncSession], SessionService]

# What a database or key problem looks like. Each is logged by type only (the message of a
# database error can carry SQL parameters) and answered 503.
_STORE_ERRORS = (SQLAlchemyError, OSError, AuthConfigError)


def _unauthorized() -> HTTPException:
    return HTTPException(status_code=401, detail="Not authenticated")


def _forbidden() -> HTTPException:
    return HTTPException(status_code=403, detail="Forbidden")


def _unavailable() -> HTTPException:
    return HTTPException(status_code=503, detail="Service unavailable")


class SessionCoreBackend:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        reader: OktaTokenReader,
        service_factory: ServiceFactory,
        settings_provider: Callable[[], Settings],
        client_factory: Callable[[], httpx.AsyncClient],
        policy: SessionPolicy,
        warning_seconds: int | None = None,
        only_user_type: str | None = None,
    ) -> None:
        # Only this kind of user may sign in here (the staff BFF: `internal`); None: any.
        self._only_user_type = only_user_type
        # None: whatever the sign-in settings say (tests); the app passes the derived value.
        self._warning_seconds = warning_seconds
        self._sessionmaker = sessionmaker
        self._reader = reader
        self._service = service_factory
        self._settings = settings_provider
        self._client_factory = client_factory
        self._policy = policy

    def cookie_max_age(self) -> int:
        return int(self._policy.max_lifetime.total_seconds())

    # -- sign in ---------------------------------------------------------------------------

    async def login(
        self,
        claims: dict[str, object],
        tokens: TokenSet,
        *,
        dpop_key: DPoPKey | None = None,
    ) -> str:
        try:
            okta = await self._reader.read_async(tokens.access_token)
        except OktaUnavailable as e:
            # Okta's keys could not be fetched: retryable, not a refusal of this sign-in.
            log.error("login_unavailable", reason="okta_keys_unavailable")
            raise _unavailable() from e
        except InvalidOktaToken as e:
            log.warning("login_refused", reason="invalid_access_token")
            raise LoginRefused("invalid_access_token") from e
        if not okta.has_uid:
            log.warning("login_refused", reason="no_uid")
            raise LoginRefused("no_uid")

        email = await self._email_to_link_on(claims, okta, tokens)
        refusal: str | None = None
        issued_secret: str | None = None
        try:
            async with self._sessionmaker.begin() as db:
                user = await find_login_user(
                    db,
                    okta_user_id=okta.idp_user_id,
                    email=email,
                    only_user_type=self._only_user_type,
                )
                if user is None:
                    refusal = "no_user"
                else:
                    keep_refresh = user.user_type == UserType.INTERNAL
                    # SessionService.login ends the user's other sessions (one session per user)
                    # once the sign-in is valid, under a lock on the user row.
                    try:
                        issued = await self._service(db).login(
                            okta,
                            user,
                            refresh_token=tokens.refresh_token if keep_refresh else None,
                        )
                        issued_secret = issued.secret
                        await record_login(db, user.uid)  # only a sign-in that got a session
                    except NotActive:
                        refusal = "not_active"
                    except NoRole:
                        refusal = REFUSED_NO_ROLE
                    except NoTenant:
                        refusal = "no_tenant"
                    except InvalidOktaToken:
                        refusal = "no_uid"
        except _STORE_ERRORS as e:
            log.error("session_store_failed", operation="login", error=type(e).__name__)
            raise _unavailable() from e

        # Raised only now: the transaction above has committed whatever the refusal recorded
        # (for example the sessions a user with no role loses).
        if issued_secret is None:
            # A refused sign-in: the line carries the caller's address (`client_ip`) from the
            # request context. Which database row, if any, the attempt matched stays in the
            # audit record; the log names no person.
            # TODO(CM): also send this refusal to CM once that process is defined; the log stays.
            log.warning("login_refused", reason=refusal)
            raise LoginRefused(refusal or "unknown")
        return issued_secret

    async def login_with_password(self, email: str, password: str, *, only_user_type: str) -> str:
        """Start a session for an email and password (local, dev and QA only, see `password_login`).

        Returns the cookie value, like `login`. Raises `LoginRefused` (its text is the reason, for
        the log only) or 503 when the store cannot answer. Nothing is stored or logged about the
        password. The credential check and the session are two transactions: the attempt counters
        of a wrong password must commit even though the sign-in is refused."""
        started = time.monotonic()
        try:
            async with check_slot(), self._sessionmaker.begin() as db:
                checked = await check_credentials(
                    db, email=email, password=password, only_user_type=only_user_type
                )
        except CheckBusy as e:
            log.warning("password_login_busy", operation="password_login")
            raise _unavailable() from e
        except _STORE_ERRORS as e:
            log.error("session_store_failed", operation="password_login", error=type(e).__name__)
            raise _unavailable() from e
        user = checked.user
        if user is None:
            log.warning(
                "password_login_refused",
                reason=checked.refusal,
                duration_ms=round((time.monotonic() - started) * 1000, 2),
            )
            raise LoginRefused(checked.refusal or "unknown")

        # What an Okta sign-in would have verified, built here: the id is the user's own, there is
        # no Okta session, and `has_uid` is true because the id is ours, not a fallback to `sub`.
        claims = OktaClaims(
            subject=str(user.uid),
            idp_user_id=str(user.uid),
            issuer=LOCAL_ISSUER,
            email=None,
            groups=frozenset(),
            session_id=None,
            has_uid=True,
        )
        refusal: str | None = None
        issued_secret: str | None = None
        try:
            async with self._sessionmaker.begin() as db:
                try:
                    issued = await self._service(db).login(claims, user, refresh_token=None)
                    issued_secret = issued.secret
                    await record_login(db, user.uid)  # only a sign-in that got a session
                except NotActive:
                    refusal = "not_active"
                except NoRole:
                    refusal = REFUSED_NO_ROLE
                except NoTenant:
                    refusal = "no_tenant"
        except _STORE_ERRORS as e:
            log.error("session_store_failed", operation="password_login", error=type(e).__name__)
            raise _unavailable() from e
        if issued_secret is None:
            log.warning(
                "password_login_refused",
                reason=refusal,
                user_id=str(user.uid),
                duration_ms=round((time.monotonic() - started) * 1000, 2),
            )
            raise LoginRefused(refusal or "unknown")
        log.info(
            "password_login_succeeded",
            user_id=str(user.uid),
            user_type=user.user_type,
            duration_ms=round((time.monotonic() - started) * 1000, 2),
        )
        return issued_secret

    async def password_status(self, email: str, *, only_user_type: str) -> CredentialStatus:
        """Whether the address has chosen a password (local, dev and QA only). One read; 503 on a
        store error. The answer says whether the account exists (the page shows its button only for
        one) and gives the two questions when no password is set; the request limit guards it."""
        try:
            async with self._sessionmaker() as db:
                return await credential_status(db, email=email, only_user_type=only_user_type)
        except _STORE_ERRORS as e:
            log.error("session_store_failed", operation="password_status", error=type(e).__name__)
            raise _unavailable() from e

    async def choose_password(
        self,
        email: str,
        *,
        only_user_type: str,
        answer_1: str,
        answer_2: str,
        password: str,
    ) -> None:
        """Choose the first password (local, dev and QA only): needs both answers recorded for the
        user. Raises `PasswordRefused` for a password that breaks the rules and
        `LoginRefused` (reason for the log only) for anything else; 503 on a store error. It does
        not sign the user in: the caller signs in with the new password as with any other."""
        started = time.monotonic()
        try:
            async with check_slot(), self._sessionmaker.begin() as db:
                result = await setup_password(
                    db,
                    email=email,
                    only_user_type=only_user_type,
                    answer_1=answer_1,
                    answer_2=answer_2,
                    password=password,
                )
        except CheckBusy as e:
            log.warning("password_login_busy", operation="choose_password")
            raise _unavailable() from e
        except _STORE_ERRORS as e:
            log.error("session_store_failed", operation="choose_password", error=type(e).__name__)
            raise _unavailable() from e
        duration = round((time.monotonic() - started) * 1000, 2)
        if result.user is None:
            log.warning("password_setup_refused", reason=result.refusal, duration_ms=duration)
            raise LoginRefused(result.refusal or "unknown")
        log.info(
            "password_chosen",
            user_id=str(result.user.uid),
            user_type=result.user.user_type,
            duration_ms=duration,
        )

    async def _email_to_link_on(
        self, claims: dict[str, object], okta: OktaClaims, tokens: TokenSet
    ) -> str | None:
        """The email to match a person on, or None. Only needed when the Okta id is not recorded
        yet (a first sign-in, and staff, who are matched by email). Never inside a transaction:
        it may call Okta."""
        try:
            async with self._sessionmaker.begin() as db:
                if await is_linked(db, okta.idp_user_id):
                    return None
        except _STORE_ERRORS as e:
            log.error("session_store_failed", operation="login_lookup", error=type(e).__name__)
            raise _unavailable() from e
        return await self._verified_email(claims, okta, tokens)

    async def _verified_email(
        self, claims: dict[str, object], okta: OktaClaims, tokens: TokenSet
    ) -> str | None:
        """An email Okta has vouched for, or None. An address is the key that attaches a sign-in
        to a staff row or an invited customer, so it must be proven: absence of the claim is not
        proof. Okta's authorization-code ID token carries no email_verified, so unless the ID token
        says so itself, ask /userinfo."""
        verified = claims.get("email_verified")
        if verified is False:
            log.info("email_not_verified", source="id_token")
            return None
        email = claims.get("email")
        if verified is True and isinstance(email, str) and email.strip():
            return email.strip()
        return await self._userinfo_email(okta, tokens.access_token)

    async def _userinfo_email(self, okta: OktaClaims, access_token: str) -> str | None:
        """The one other use of the access token: the IdP's /userinfo. Its email counts only if
        Okta says email_verified is true and the answer is about the same account as the token.
        The token is dropped right after."""
        settings = self._settings()
        try:
            async with self._client_factory() as client:
                resp = await client.get(
                    f"{settings.issuer}/v1/userinfo",
                    headers={"Authorization": f"Bearer {access_token}"},
                )
            resp.raise_for_status()
            info = resp.json()
        except (httpx.HTTPError, ValueError) as e:
            log.warning("userinfo_failed", error=type(e).__name__)
            return None
        if not isinstance(info, dict) or info.get("email_verified") is not True:
            log.info("email_not_verified", source="userinfo")
            return None
        if info.get("sub") != okta.idp_user_id:
            log.warning("userinfo_subject_mismatch")
            return None
        email = info.get("email")
        return email.strip() if isinstance(email, str) and email.strip() else None

    # -- every request ---------------------------------------------------------------------

    async def authenticate(self, cookie: str) -> AuthContext:
        """The signed-in user for this cookie, or 401 / 503.

        Permissions are read from the database on every service call (staff roles are assigned in
        the portal, not carried by the Okta token), so there is nothing to re-read from Okta here.
        """
        problem: str | None = None
        view: SessionView | None = None
        identity: UserIdentity | None = None
        has_permission = False
        try:
            async with self._sessionmaker.begin() as db:
                try:
                    view = await self._service(db).authenticate(cookie)
                    identity = await identity_for(db, view.user_uid)
                    codes = await DbPermissionStore(db).codes_for_user(
                        view.user_uid, view.user_type
                    )
                    has_permission = bool(codes)
                except SessionInvalid as e:
                    problem = e.reason  # the deletion it made commits when this block exits
        except _STORE_ERRORS as e:
            log.error("session_store_failed", operation="authenticate", error=type(e).__name__)
            raise _unavailable() from e

        if problem is not None:
            log.info("session_rejected", reason=problem)
            raise _unauthorized()
        assert view is not None  # either a problem or a view
        return _context(view, identity, has_permission)

    async def session_status(self, cookie: str, *, extend: bool) -> dict[str, int]:
        """The time left before the session times out (the sign-in timeout warning).

        Reading is not activity. `extend=True` ("stay signed in") applies every session rule and
        counts as activity. One transaction either way, so the answer is about one read of the
        session (it cannot be deleted between a check and a second read).
        """
        view: SessionView | None = None
        problem: str | None = None
        try:
            async with self._sessionmaker.begin() as db:
                if extend:
                    try:
                        view = await self._service(db).authenticate(cookie)
                    except SessionInvalid as e:
                        problem = e.reason  # the deletion it made commits when this block exits
                else:
                    view = await DbSessionStore(db).get_by_hash(hash_secret(cookie))
        except _STORE_ERRORS as e:
            log.error("session_store_failed", operation="session_status", error=type(e).__name__)
            raise _unavailable() from e
        now = datetime.now(UTC)
        if problem is not None:
            log.info("session_rejected", reason=problem)
            raise _unauthorized()
        if view is None or session_problem(view, self._policy, now) is not None:
            raise _unauthorized()
        idle = max(0, int((view.last_seen_at + self._policy.idle_timeout - now).total_seconds()))
        absolute = max(0, int((view.expires_at - now).total_seconds()))
        return {
            "idleExpiresIn": idle,
            "absoluteExpiresIn": absolute,
            "expiresIn": min(idle, absolute),
            "warningSeconds": (
                self._warning_seconds
                if self._warning_seconds is not None
                else self._settings().session_warning_seconds
            ),
        }

    # -- calling a service -----------------------------------------------------------------

    async def service_token_for(self, cookie: str, audience: str) -> str:
        """A short-lived token for one service, naming the user, the session and the tenants.

        The session is authenticated first (401 or 503), in the same transaction that reads the
        tenants for the token: one read of the session, not two. A user who has no tenant, or too
        many to list in one token, is refused with a generic 403.
        """
        started = time.monotonic()
        token: str | None = None
        refusal: str | None = None
        problem: str | None = None
        user_id = session_id = ""
        try:
            async with self._sessionmaker.begin() as db:
                service = self._service(db)
                try:
                    view = await service.authenticate(cookie)
                except SessionInvalid as e:
                    problem = e.reason  # the deletion it made commits when this block exits
                else:
                    user_id, session_id = str(view.user_uid), str(view.uid)
                    try:
                        token = await service.service_token(view, audience)
                    except (NoTenant, TooManyTenants) as e:
                        refusal = type(e).__name__
        except _STORE_ERRORS as e:
            log.error("session_store_failed", operation="service_token", error=type(e).__name__)
            raise _unavailable() from e
        if problem is not None:
            log.info("session_rejected", reason=problem)
            raise _unauthorized()
        if token is None:
            log.warning("service_token_refused", reason=refusal, audience=audience)
            raise _forbidden()
        log.info(
            "service_token_minted",
            user_id=user_id,
            session_id=session_id,
            audience=audience,
            duration_ms=round((time.monotonic() - started) * 1000, 2),
        )
        return token

    # -- sign out --------------------------------------------------------------------------

    async def logout(self, cookie: str) -> None:
        """End every session of the user (ADR-0006: sign-out ends them all), then revoke the stored
        Okta refresh token, best effort. In that order: if the delete fails the sessions are still
        live and the token must not already be dead."""
        refresh_token: str | None = None
        try:
            async with self._sessionmaker.begin() as db:
                view = await DbSessionStore(db).get_by_hash(hash_secret(cookie))
                if view is not None:
                    try:
                        refresh_token = await self._service(db).refresh_token(view.uid)
                    except AuthConfigError:
                        # The encryption key changed: there is nothing to revoke, but the
                        # user must still be able to sign out.
                        log.warning("refresh_token_unreadable", session_id=str(view.uid))
        except _STORE_ERRORS as e:
            log.error("session_store_failed", operation="logout_read", error=type(e).__name__)
            raise _unavailable() from e

        try:
            async with self._sessionmaker.begin() as db:
                await self._service(db).logout(cookie)
        except _STORE_ERRORS as e:
            log.error("session_store_failed", operation="logout", error=type(e).__name__)
            raise _unavailable() from e

        if refresh_token is not None:
            try:
                async with self._client_factory() as client:
                    # revoke_token swallows network errors itself.
                    await revoke_token(
                        client, self._settings(), token=refresh_token, hint="refresh_token"
                    )
            except Exception as e:  # noqa: BLE001  best effort: the sessions are already gone
                # Type only: the message of a provider error can carry request details.
                log.warning("refresh_token_revoke_failed", error=type(e).__name__)


def _context(view: SessionView, identity: UserIdentity | None, has_permission: bool) -> AuthContext:
    """The signed-in user for route code. Holds no token and no group list; the email and name
    are read from the user row for this request only.

    A staff row counts as staff only while the person holds at least one permission through a
    portal role: losing every role takes the BFF's staff access away on the next request, not
    at the end of the session."""
    idp_user_id = identity.idp_user_id if identity else ""
    context: dict[str, Any] = {
        "user_id": idp_user_id or str(view.user_uid),
        "idp_user_id": idp_user_id,
        "org_id": "",
        "email": identity.email if identity else "",
        "name": identity.name if identity else "",
        "groups": [],
        "is_internal": view.user_type == UserType.INTERNAL and has_permission,
        "user_uid": view.user_uid,
        "session_uid": view.uid,
    }
    return AuthContext(**context)
