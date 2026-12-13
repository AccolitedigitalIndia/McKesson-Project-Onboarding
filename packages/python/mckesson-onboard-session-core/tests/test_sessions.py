"""The session rules, with in-memory stores (see conftest.py)."""

from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import timedelta

import pytest
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from structlog.testing import capture_logs

from session_core.errors import (
    AuthConfigError,
    InvalidOktaToken,
    NoRole,
    NotActive,
    NoTenant,
    RoleRefreshRequired,
    SessionInvalid,
    TooManyTenants,
)
from session_core.okta import OktaClaims
from session_core.policy import SessionPolicy
from session_core.sessions import (
    NewSession,
    SessionService,
    SessionView,
    TokenVault,
    UserRef,
    hash_secret,
    new_secret,
    session_problem,
)
from session_core.tokens import KeySet, ServiceTokenIssuer, ServiceTokenVerifier
from testing.memory import (
    Clock,
    MemoryAudit,
    MemoryPermissions,
    MemoryStore,
    MemoryTenants,
    make_user,
    set_status,
)

AUDIENCE = "user-service"
EMAIL = "staff@mckesson.example"


def claims(groups: set[str] | None = None) -> OktaClaims:
    return OktaClaims(
        subject="00u1",
        idp_user_id="00u1",
        issuer="https://idp.example.test",
        email=EMAIL,
        groups=frozenset(groups if groups is not None else {"Specialist"}),
        session_id="sid-1",
    )


async def test_a_token_without_a_uid_cannot_sign_in(env: Env) -> None:
    user = make_user(env.store)
    no_uid = replace(claims(), has_uid=False)
    with pytest.raises(InvalidOktaToken):
        await env.service().login(no_uid, user)
    assert env.store.rows == {}


class Env:
    def __init__(self, policy: SessionPolicy | None = None) -> None:
        self.store = MemoryStore()
        self.permissions = MemoryPermissions(
            matrix={
                "Specialist": {"case.view", "case.update"},
                "TeamLead": {"case.view", "case.assign"},
                "primary": {"case.view", "invite.send"},
                "secondary": {"case.view"},
            }
        )
        self.tenants = MemoryTenants()
        self.audit = MemoryAudit()
        self.clock = Clock()
        self.policy = policy or SessionPolicy.from_env({})
        key = ec.generate_private_key(ec.SECP256R1())
        private = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ).decode()
        self.public = (
            key.public_key()
            .public_bytes(
                serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
            )
            .decode()
        )
        self.issuer = ServiceTokenIssuer(
            KeySet.from_pem(private, "k1"), "bff-internal", self.policy
        )
        self.vault = TokenVault([Fernet.generate_key().decode()])

    def service(self, vault: TokenVault | None = None) -> SessionService:
        return SessionService(
            self.store,
            self.permissions,
            self.tenants,
            self.issuer,
            self.audit,
            self.policy,
            vault=vault,
            clock=self.clock,
        )


@pytest.fixture
def env() -> Env:
    return Env()


# --- the secret ------------------------------------------------------------------------------


def test_secrets_are_long_and_unique() -> None:
    secrets = {new_secret() for _ in range(50)}
    assert len(secrets) == 50
    assert all(len(s) >= 43 for s in secrets)  # 256 bits, base64url


def test_only_a_hash_of_the_secret_is_kept(env: Env) -> None:
    secret = new_secret()
    assert hash_secret(secret) != secret.encode()
    assert len(hash_secret(secret)) == 32
    assert hash_secret(secret) == hash_secret(secret)


# --- sign-in ---------------------------------------------------------------------------------


async def test_a_staff_member_signs_in_with_the_roles_assigned_in_the_portal(env: Env) -> None:
    user = make_user(env.store)
    env.permissions.staff_roles[user.uid] = {"Specialist"}
    issued = await env.service().login(claims(set()), user)  # Okta sends staff no groups
    assert env.permissions.rewrites == 0  # nothing is written from the sign-in
    view = await env.service().authenticate(issued.secret)
    assert view.user_uid == user.uid
    assert view.uid == issued.session_uid
    assert issued.expires_at == env.clock.now + env.policy.max_lifetime


async def test_the_secret_is_never_stored(env: Env) -> None:
    user = make_user(env.store)
    issued = await env.service().login(claims(), user)
    row = env.store.rows[issued.session_uid]
    assert row.token_hash == hash_secret(issued.secret)
    assert issued.secret.encode() not in row.token_hash


async def test_a_new_sign_in_ends_the_users_other_sessions(env: Env) -> None:
    user = make_user(env.store)
    first = await env.service().login(claims(), user)
    second = await env.service().login(claims(), user)
    assert first.secret != second.secret
    assert first.session_uid != second.session_uid
    assert list(env.store.rows) == [second.session_uid]  # one session per user


async def test_a_new_sign_in_leaves_other_users_sessions_alone(env: Env) -> None:
    other = make_user(env.store)
    kept = await env.service().login(claims(), other)
    user = make_user(env.store)
    await env.service().login(claims(), user)
    assert kept.session_uid in env.store.rows and len(env.store.rows) == 2


async def test_the_user_row_is_locked_before_the_old_sessions_are_ended(env: Env) -> None:
    """Two simultaneous sign-ins must take turns, or both could leave a session behind."""
    user = make_user(env.store)
    await env.service().login(claims(), user)
    env.store.calls.clear()
    await env.service().login(claims(), user)
    assert env.store.calls[:2] == ["lock_user", "delete_for_user"]


@pytest.mark.parametrize("problem", ["not_active", "no_tenant"])
async def test_a_refused_sign_in_leaves_the_existing_session_alone(env: Env, problem: str) -> None:
    user = make_user(env.store, "external")
    env.tenants.by_user[user.uid] = frozenset({uuid.uuid4()})
    env.permissions.roles[user.uid] = "primary"
    live = await env.service().login(claims(), user)
    attempt = user
    if problem == "not_active":
        attempt = replace(user, status="disabled")
        refused: type[Exception] = NotActive
    else:
        env.tenants.by_user[user.uid] = frozenset()
        refused = NoTenant
    with pytest.raises(refused):
        await env.service().login(claims(), attempt)
    assert list(env.store.rows) == [live.session_uid]


async def test_ending_other_sessions_is_audited_only_when_there_were_any(env: Env) -> None:
    user = make_user(env.store)
    await env.service().login(claims(), user)
    assert [e[0] for e in env.audit.events] == ["session_started"]  # nothing ended
    await env.service().login(claims(), user)
    assert [e[0] for e in env.audit.events] == [
        "session_started",
        "sessions_ended",
        "session_started",
    ]
    assert env.audit.events[1][3] == "new_sign_in"


@pytest.mark.parametrize("status", ["invited", "disabled"])
async def test_a_user_who_is_not_active_cannot_sign_in(env: Env, status: str) -> None:
    user = make_user(env.store, status=status)
    with pytest.raises(NotActive):
        await env.service().login(claims(), user)
    assert env.store.rows == {}
    assert env.store.users[user.uid].status == status  # sign-in never activates anyone


async def test_a_staff_member_with_no_portal_role_gets_no_session_and_loses_old_ones(
    env: Env,
) -> None:
    user = make_user(env.store)
    await env.service().login(claims(), user)  # a live session while they still held a role
    env.permissions.staff_roles[user.uid] = set()  # an admin removed their role
    with pytest.raises(NoRole):
        await env.service().login(claims(), user)
    assert env.store.rows == {}  # no permission, no session at all


async def test_an_external_user_gets_permissions_from_their_role_not_their_groups(env: Env) -> None:
    user = make_user(env.store, "external")
    tenant = uuid.uuid4()
    env.tenants.by_user[user.uid] = frozenset({tenant})
    env.permissions.roles[user.uid] = "primary"
    issued = await env.service().login(claims({"Specialist"}), user)
    assert env.permissions.rewrites == 0
    assert env.store.rows[issued.session_uid].user_uid == user.uid


async def test_an_external_user_without_a_tenant_cannot_sign_in(env: Env) -> None:
    user = make_user(env.store, "external")
    env.permissions.roles[user.uid] = "primary"
    with pytest.raises(NoTenant):
        await env.service().login(claims(), user)


async def test_an_external_user_without_a_role_cannot_sign_in(env: Env) -> None:
    user = make_user(env.store, "external")
    env.tenants.by_user[user.uid] = frozenset({uuid.uuid4()})
    with pytest.raises(NoRole):
        await env.service().login(claims(), user)


async def test_sign_in_and_session_end_are_audited_with_ids_only(env: Env) -> None:
    user = make_user(env.store)
    issued = await env.service().login(claims(), user)
    await env.service().logout(issued.secret)
    events = [e[0] for e in env.audit.events]
    assert events == ["session_started", "sessions_ended"]
    for _, user_uid, session_uid, reason in env.audit.events:
        assert user_uid == user.uid
        assert session_uid in (None, issued.session_uid)
        assert reason in (None, "logout")


# --- every request ---------------------------------------------------------------------------


async def test_an_unknown_secret_is_refused(env: Env) -> None:
    with pytest.raises(SessionInvalid) as caught:
        await env.service().authenticate("made-up")
    assert caught.value.reason == "unknown"


async def test_an_idle_session_ends(env: Env) -> None:
    user = make_user(env.store)
    issued = await env.service().login(claims(), user)
    env.clock.advance(seconds=301)
    with pytest.raises(SessionInvalid) as caught:
        await env.service().authenticate(issued.secret)
    assert caught.value.reason == "idle"
    assert env.store.rows == {}


async def test_activity_keeps_a_session_alive_until_the_maximum_lifetime() -> None:
    env = Env(SessionPolicy.from_env({"SESSION_ROLE_REFRESH_SECONDS": "86400"}))
    user = make_user(env.store)
    issued = await env.service().login(claims(), user)
    for _ in range(120):  # 120 x 290 s is more than the 8 h maximum
        env.clock.advance(seconds=290)
        try:
            await env.service().authenticate(issued.secret)
        except SessionInvalid as ended:
            assert ended.reason == "expired"
            assert env.clock.now >= issued.expires_at
            return
    pytest.fail("the session never reached its maximum lifetime")


async def test_a_user_who_is_disabled_loses_the_session(env: Env) -> None:
    user = make_user(env.store)
    issued = await env.service().login(claims(), user)
    set_status(env.store, user, "disabled")
    with pytest.raises(SessionInvalid) as caught:
        await env.service().authenticate(issued.secret)
    assert caught.value.reason == "user_not_active"
    assert env.store.rows == {}


async def test_last_seen_is_written_only_when_the_touch_interval_has_passed(env: Env) -> None:
    user = make_user(env.store)
    issued = await env.service().login(claims(), user)
    started = env.clock.now
    env.clock.advance(seconds=10)
    await env.service().authenticate(issued.secret)
    assert env.store.rows[issued.session_uid].last_seen_at == started
    env.clock.advance(seconds=25)
    await env.service().authenticate(issued.secret)
    assert env.store.rows[issued.session_uid].last_seen_at == env.clock.now


# --- role refresh (no longer needed: permissions are read on every call) --------------------


async def test_a_staff_session_never_needs_a_role_refresh(env: Env) -> None:
    user = make_user(env.store)
    issued = await env.service().login(claims(), user)
    for _ in range(4):  # 1000 s: far past the 900 s refresh interval of the earlier design
        env.clock.advance(seconds=250)
        await env.service().authenticate(issued.secret)  # never RoleRefreshRequired


async def test_an_external_session_never_needs_a_role_refresh(env: Env) -> None:
    user = make_user(env.store, "external")
    env.tenants.by_user[user.uid] = frozenset({uuid.uuid4()})
    env.permissions.roles[user.uid] = "primary"  # read on every call
    issued = await env.service().login(claims(), user)
    for _ in range(6):
        env.clock.advance(seconds=200)
        await env.service().authenticate(issued.secret)


async def test_refresh_roles_keeps_a_session_whose_user_still_holds_a_role(env: Env) -> None:
    user = make_user(env.store)
    issued = await env.service().login(claims(), user)
    assert await env.service().refresh_roles(issued.session_uid, claims(), user.uid) is True
    assert env.permissions.rewrites == 0  # it never writes permissions any more
    assert issued.session_uid in env.store.rows


async def test_a_role_removed_in_the_portal_ends_the_session_at_the_next_refresh(env: Env) -> None:
    user = make_user(env.store)
    issued = await env.service().login(claims(), user)
    env.permissions.staff_roles[user.uid] = set()
    # Nothing is raised after the writes: a caller whose transaction rolls back on an exception
    # would undo them. The caller commits, then answers 401 when this returns False.
    assert await env.service().refresh_roles(issued.session_uid, claims(), user.uid) is False
    assert env.store.rows == {}


# --- sign-out --------------------------------------------------------------------------------


async def _extra_session(env: Env, user: UserRef) -> uuid.UUID:
    """A second live session for one user. Sign-in never leaves two (one session per user), but
    rows can exist, e.g. from before that rule, and sign-out and the Okta hook must end them all."""
    now = env.clock.now
    view = await env.store.create(
        NewSession(
            user_uid=user.uid,
            token_hash=hash_secret(new_secret()),
            idp_issuer="https://idp.example.test",
            idp_session_id=None,
            expires_at=now + timedelta(hours=1),
            now=now,
            refresh_token_enc=None,
        )
    )
    return view.uid


async def test_signing_out_ends_every_session_of_the_user(env: Env) -> None:
    user = make_user(env.store)
    other = make_user(env.store)
    laptop = await env.service().login(claims(), user)
    phone = await _extra_session(env, user)
    colleague = await env.service().login(claims(), other)
    await env.service().logout(laptop.secret)
    assert laptop.session_uid not in env.store.rows and phone not in env.store.rows
    with pytest.raises(SessionInvalid):
        await env.service().authenticate(laptop.secret)
    await env.service().authenticate(colleague.secret)  # someone else is untouched


async def test_signing_out_with_an_unknown_secret_is_harmless(env: Env) -> None:
    await env.service().logout("made-up")
    assert env.audit.events == []


async def test_ending_a_users_sessions_reports_how_many_and_why(env: Env) -> None:
    user = make_user(env.store)
    await env.service().login(claims(), user)
    await _extra_session(env, user)
    assert await env.service().end_user_sessions(user.uid, "okta_deactivated") == 2
    assert env.audit.events[-1] == ("sessions_ended", user.uid, None, "okta_deactivated")


# --- service tokens --------------------------------------------------------------------------


async def test_a_service_token_carries_the_user_the_session_and_the_tenants(env: Env) -> None:
    user = make_user(env.store, "external")
    tenants = frozenset({uuid.uuid4(), uuid.uuid4()})
    env.tenants.by_user[user.uid] = tenants
    env.permissions.roles[user.uid] = "secondary"
    issued = await env.service().login(claims(), user)
    service = env.service()
    token = await service.service_token(await service.authenticate(issued.secret), AUDIENCE)
    verified = ServiceTokenVerifier({"k1": env.public}, "bff-internal", AUDIENCE).verify(token)
    assert verified.user_uid == user.uid
    assert verified.session_uid == issued.session_uid
    assert verified.tenant_uids == tenants


async def test_the_tenants_are_read_again_for_every_token(env: Env) -> None:
    user = make_user(env.store, "external")
    first, second = uuid.uuid4(), uuid.uuid4()
    env.tenants.by_user[user.uid] = frozenset({first})
    env.permissions.roles[user.uid] = "secondary"
    issued = await env.service().login(claims(), user)
    service = env.service()
    view = await service.authenticate(issued.secret)
    verifier = ServiceTokenVerifier({"k1": env.public}, "bff-internal", AUDIENCE)
    assert verifier.verify(await service.service_token(view, AUDIENCE)).tenant_uids == {first}
    env.tenants.by_user[user.uid] = frozenset({second})  # removed from one, added to another
    assert verifier.verify(await service.service_token(view, AUDIENCE)).tenant_uids == {second}


async def test_a_user_with_too_many_tenants_gets_no_token(env: Env) -> None:
    small = Env(SessionPolicy.from_env({"SERVICE_TOKEN_MAX_TENANTS": "2"}))
    user = make_user(small.store, "external")
    small.tenants.by_user[user.uid] = frozenset(uuid.uuid4() for _ in range(3))
    small.permissions.roles[user.uid] = "secondary"
    issued = await small.service().login(claims(), user)
    service = small.service()
    with pytest.raises(TooManyTenants):
        await service.service_token(await service.authenticate(issued.secret), AUDIENCE)


# --- the Okta refresh token ------------------------------------------------------------------


async def test_the_refresh_token_is_stored_encrypted_and_can_be_read_back(env: Env) -> None:
    user = make_user(env.store)
    service = env.service(vault=env.vault)
    issued = await service.login(claims(), user, refresh_token="okta-refresh-token-value")
    stored = env.store.rows[issued.session_uid].refresh_token_enc
    assert stored is not None
    assert b"okta-refresh-token-value" not in stored
    assert await service.refresh_token(issued.session_uid) == "okta-refresh-token-value"


async def test_a_refresh_token_is_never_stored_without_an_encryption_key(env: Env) -> None:
    user = make_user(env.store)
    with pytest.raises(AuthConfigError):
        await env.service(vault=None).login(claims(), user, refresh_token="secret")
    assert env.store.rows == {}


async def test_no_refresh_token_means_nothing_is_stored(env: Env) -> None:
    user = make_user(env.store)
    issued = await env.service().login(claims(), user)
    assert env.store.rows[issued.session_uid].refresh_token_enc is None
    assert await env.service().refresh_token(issued.session_uid) is None


def test_the_vault_reads_keys_from_the_environment_and_rotates() -> None:
    old, new = Fernet.generate_key().decode(), Fernet.generate_key().decode()
    sealed = TokenVault.from_env({"SESSION_REFRESH_TOKEN_KEYS": old}).encrypt("value")  # type: ignore[union-attr]
    rotated = TokenVault.from_env({"SESSION_REFRESH_TOKEN_KEYS": f"{new},{old}"})
    assert rotated is not None and rotated.decrypt(sealed) == "value"
    assert TokenVault.from_env({}) is None
    with pytest.raises(AuthConfigError, match="SESSION_REFRESH_TOKEN_KEYS"):
        TokenVault.from_env({"SESSION_REFRESH_TOKEN_KEYS": "not-a-fernet-key"})


def test_user_ref_is_immutable() -> None:
    user = UserRef(uid=uuid.uuid4(), user_type="internal", status="active")
    with pytest.raises(AttributeError):
        user.status = "disabled"  # type: ignore[misc]


# --- the refresh token rotates -----------------------------------------------------------------


async def test_a_rotated_refresh_token_replaces_the_stored_one(env: Env) -> None:
    user = make_user(env.store)
    service = env.service(vault=env.vault)
    issued = await service.login(claims(), user, refresh_token="first")
    await service.rotate_refresh_token(issued.session_uid, "second")
    assert await service.refresh_token(issued.session_uid) == "second"
    stored = env.store.rows[issued.session_uid].refresh_token_enc
    assert stored is not None and b"second" not in stored


async def test_rotating_a_token_for_an_ended_session_reports_it_lost(env: Env) -> None:
    user = make_user(env.store)
    service = env.service(vault=env.vault)
    issued = await service.login(claims(), user, refresh_token="first")
    await service.logout(issued.secret)
    assert await service.rotate_refresh_token(issued.session_uid, "second") is False


async def test_rotating_without_an_encryption_key_is_refused(env: Env) -> None:
    user = make_user(env.store)
    issued = await env.service().login(claims(), user)
    with pytest.raises(AuthConfigError):
        await env.service(vault=None).rotate_refresh_token(issued.session_uid, "new")


# --- expired sessions are purged -----------------------------------------------------------------


async def test_expired_sessions_are_purged_in_batches(env: Env) -> None:
    old = [await env.service().login(claims(), make_user(env.store)) for _ in range(3)]
    env.clock.advance(hours=9)
    fresh = await env.service().login(claims(), make_user(env.store))
    assert await env.service().purge_expired(limit=2) == 2
    assert await env.service().purge_expired(limit=2) == 1
    assert await env.service().purge_expired(limit=2) == 0
    assert set(env.store.rows) == {fresh.session_uid}
    assert all(i.session_uid not in env.store.rows for i in old)


# --- one rule for "is this session live", shared with the services ----------------------------


def _view(env: Env, **overrides: object) -> SessionView:
    now = env.clock.now
    values: dict[str, object] = {
        "uid": uuid.uuid4(),
        "user_uid": uuid.uuid4(),
        "user_type": "internal",
        "user_status": "active",
        "idp_issuer": "https://idp.example.test",
        "expires_at": now + timedelta(hours=1),
        "last_seen_at": now,
        "role_refreshed_at": now,
    }
    values.update(overrides)
    return SessionView(**values)  # type: ignore[arg-type]


def test_a_live_session_has_no_problem(env: Env) -> None:
    assert session_problem(_view(env), env.policy, env.clock.now) is None


def test_the_session_problems_are_named(env: Env) -> None:
    now = env.clock.now
    one_second = timedelta(seconds=1)
    assert session_problem(_view(env, expires_at=now), env.policy, now) == "expired"
    assert session_problem(_view(env, expires_at=now - one_second), env.policy, now) == "expired"
    idle = now - env.policy.idle_timeout
    assert session_problem(_view(env, last_seen_at=idle), env.policy, now) is None  # the limit
    assert session_problem(_view(env, last_seen_at=idle - one_second), env.policy, now) == "idle"
    for status in ("disabled", "invited"):
        problem = session_problem(_view(env, user_status=status), env.policy, now)
        assert problem == "user_not_active"


# --- logging (ADR-0005) -------------------------------------------------------------------------


async def test_session_events_are_logged_with_ids_and_no_personal_data(env: Env) -> None:
    user = make_user(env.store)
    service = SessionService(
        env.store, env.permissions, env.tenants, env.issuer, None, env.policy, clock=env.clock
    )
    with capture_logs() as logs:
        issued = await service.login(claims(), user)
        await service.logout(issued.secret)
    events = {entry["event"]: entry for entry in logs}
    assert {"session_started", "sessions_ended"} <= set(events)
    assert events["session_started"]["session_id"] == str(issued.session_uid)
    assert events["sessions_ended"]["reason"] == "logout"
    assert EMAIL not in str(logs) and issued.secret not in str(logs)


# --- refresh_roles still checks who it is for --------------------------------------------


def test_the_refresh_requirement_still_names_the_session_and_the_user() -> None:
    session_uid, user_uid = uuid.uuid4(), uuid.uuid4()
    needed = RoleRefreshRequired(session_uid, user_uid)  # no longer raised; kept for callers
    assert (needed.session_uid, needed.user_uid) == (session_uid, user_uid)


async def test_a_refresh_for_another_user_or_issuer_is_refused_without_writing(env: Env) -> None:
    user = make_user(env.store)
    issued = await env.service().login(claims({"Specialist"}), user)
    writes = env.permissions.rewrites
    with pytest.raises(SessionInvalid) as wrong_user:
        await env.service().refresh_roles(issued.session_uid, claims({"Specialist"}), uuid.uuid4())
    assert wrong_user.value.reason == "identity_mismatch"
    other_issuer = OktaClaims(
        "00u1", "00u1", "https://other.example.test", EMAIL, frozenset({"Specialist"}), None
    )
    with pytest.raises(SessionInvalid) as wrong_issuer:
        await env.service().refresh_roles(issued.session_uid, other_issuer, user.uid)
    assert wrong_issuer.value.reason == "identity_mismatch"
    assert env.permissions.rewrites == writes and issued.session_uid in env.store.rows


async def test_a_refresh_does_not_revive_a_dead_session(env: Env) -> None:
    user = make_user(env.store)
    issued = await env.service().login(claims({"Specialist"}), user)
    writes = env.permissions.rewrites
    env.clock.advance(seconds=400)  # past the 300 s idle timeout
    with pytest.raises(SessionInvalid) as caught:
        await env.service().refresh_roles(issued.session_uid, claims({"Specialist"}), user.uid)
    assert caught.value.reason == "idle"
    assert env.permissions.rewrites == writes
    assert env.store.rows == {}


# --- an external user with no tenant gets no token ----------------------------------------


async def test_an_external_user_who_has_lost_every_tenant_gets_no_token(env: Env) -> None:
    user = make_user(env.store, "external")
    env.tenants.by_user[user.uid] = frozenset({uuid.uuid4()})
    env.permissions.roles[user.uid] = "primary"
    issued = await env.service().login(claims(), user)
    service = env.service()
    view = await service.authenticate(issued.secret)
    env.tenants.by_user[user.uid] = frozenset()  # e.g. the only tenant was disabled
    with pytest.raises(NoTenant):
        await service.service_token(view, AUDIENCE)


# --- a refused sign-in ends the user's other sessions and is recorded -----------------------


async def test_a_sign_in_without_a_role_ends_the_users_other_sessions(env: Env) -> None:
    user = make_user(env.store)
    first = await env.service().login(claims(), user)
    env.permissions.staff_roles[user.uid] = set()  # the admin removed their role
    with pytest.raises(NoRole):
        await env.service().login(claims(), user)
    assert first.session_uid not in env.store.rows
    assert env.audit.events[-1] == ("sessions_ended", user.uid, None, "no_role")


@pytest.mark.parametrize(
    ("status", "has_role", "reason", "error"),
    [
        ("invited", True, "not_active", NotActive),
        ("active", False, "no_role", NoRole),
    ],
)
async def test_a_refused_sign_in_is_recorded_with_a_reason_code(
    env: Env, status: str, has_role: bool, reason: str, error: type[Exception]
) -> None:
    user = make_user(env.store, status=status)
    if not has_role:
        env.permissions.staff_roles[user.uid] = set()
    with pytest.raises(error):
        await env.service().login(claims(), user)
    assert ("login_refused", user.uid, None, reason) in env.audit.events


async def test_a_refused_external_sign_in_without_a_tenant_is_recorded(env: Env) -> None:
    user = make_user(env.store, "external")
    with pytest.raises(NoTenant):
        await env.service().login(claims(), user)
    assert ("login_refused", user.uid, None, "no_tenant") in env.audit.events


async def test_loaded_staff_permissions_and_an_empty_external_role_are_logged(env: Env) -> None:
    service = SessionService(
        env.store, env.permissions, env.tenants, env.issuer, None, env.policy, clock=env.clock
    )
    staff = make_user(env.store)
    customer = make_user(env.store, "external")
    env.tenants.by_user[customer.uid] = frozenset({uuid.uuid4()})  # but no role in the matrix
    with capture_logs() as logs:
        await service.login(claims(), staff)
        with pytest.raises(NoRole):
            await service.login(claims(), customer)
    by_event = {entry["event"]: entry for entry in logs}
    assert by_event["permissions_loaded"]["permission_count"] == 2
    assert by_event["permissions_loaded"]["user_id"] == str(staff.uid)
    assert by_event["external_role_empty"]["user_id"] == str(customer.uid)


# --- the purge also removes idle sessions ----------------------------------------------------


async def test_idle_sessions_are_purged_too(env: Env) -> None:
    idle = await env.service().login(claims(), make_user(env.store))
    env.clock.advance(seconds=400)  # idle (300 s) but nowhere near the 8 h maximum
    live = await env.service().login(claims(), make_user(env.store))
    assert await env.service().purge_expired() == 1
    assert set(env.store.rows) == {live.session_uid}
    assert idle.session_uid not in env.store.rows


# --- the purge command ---------------------------------------------------------------------


def test_the_purge_command_needs_a_database_url() -> None:
    from session_core.purge import main

    assert main({}) == 2


def test_the_purge_command_refuses_a_bad_setting() -> None:
    from session_core.purge import main

    env = {"DATABASE_URL": "postgresql://u:p@localhost:1/none", "SESSION_PURGE_BATCH": "lots"}
    assert main(env) == 2
