"""Session-wide pytest fixtures.

Bearer tokens in this suite are signed with a test secret, not by an IdP. `_trust_test_tokens`
(autouse) stands in for the OIDC verification: it reads the claims of a test token without
checking a signature, so the rest of the auth path (claims, sessions, the interceptor) is real. A
test of the real verification (tests/test_direct_api_calls.py, the JWKS tests) replaces
`app.auth._verify_oidc_token` itself.
"""

from __future__ import annotations

import os
import time
import uuid
from collections.abc import Iterator
from typing import Any

import anthropic
import httpx
import jwt
import pytest
from fastapi import HTTPException

# `app.main` builds the app when it is imported (at collection, before any fixture runs), and
# SESSION_BACKEND defaults to db, which needs a database and keys. The suite runs on the in-process
# login, which is allowed only in local development. Set before tests/evals/conftest.py loads a
# developer's .env (it never overrides a variable that is already set).
os.environ["ENVIRONMENT"] = "local"
os.environ["SESSION_BACKEND"] = "memory"

# Single source of truth for the test JWT secret. Tests that mint their
# own tokens consume this via the `mock_jwt_secret` fixture below -
# pytest auto-discovers fixtures across files so they don't import this
# module directly (tests/ isn't on pythonpath; only src/ + shared-py
# are, per pyproject.toml).
_MOCK_JWT_SECRET = "test-secret-long-enough-for-hs256-rfc7518"


@pytest.fixture(scope="session")
def mock_jwt_secret() -> str:
    """The HS256 secret used by every test that mints a test JWT."""
    return _MOCK_JWT_SECRET


@pytest.fixture(autouse=True)
def _trust_test_tokens(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stand in for the OIDC signature check: a test token's claims are read, not verified."""
    from app import auth

    def read_claims(token: str) -> dict[str, object]:
        try:
            return jwt.decode(token, options={"verify_signature": False})
        except jwt.InvalidTokenError as exc:
            raise HTTPException(status_code=401, detail="Invalid or expired token") from exc

    monkeypatch.setattr(auth, "_verify_oidc_token", read_claims)


@pytest.fixture(autouse=True)
def _local_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ENVIRONMENT", "local")
    # A deployed app will not start without these (boot_checks); a test that sets ENVIRONMENT to
    # a deployed value and builds the app gets them. A test of the refusal deletes them.
    monkeypatch.setenv("WORKFLOW_RUNNER_URL", "http://workflow-runner.test")
    monkeypatch.setenv("WORKFLOW_RUNNER_TOKEN", "workflow-runner-token-for-tests")
    # Same for the virus scanner. A developer's own SCAN_* values must not reach the suite:
    # SCAN_BACKEND is left unset (fake locally).
    monkeypatch.setenv("SCAN_SERVICE_URL", "http://scan-service.test")
    monkeypatch.setenv("SCAN_SERVICE_API_KEY", "scan-service-key-for-tests")
    monkeypatch.delenv("SCAN_BACKEND", raising=False)
    # Document storage (boot_checks.assert_document_storage_configured). The backend is left
    # unset: none locally, so no test uploads to Azure.
    monkeypatch.setenv(
        "DOCUMENT_STORAGE_ACCOUNT_URL", "https://documents.test.blob.core.windows.net"
    )
    monkeypatch.delenv("DOCUMENT_STORAGE_BACKEND", raising=False)
    # tests/evals/conftest.py loads the developer's real .env at collection. Never
    # let its Okta login settings reach the app (they would trigger discovery calls).
    for name in (
        "OKTA_ISSUER",
        "OKTA_CLIENT_ID",
        "OKTA_CLIENT_SECRET",
        "OKTA_REDIRECT_URI",
        "WEB_ORIGIN",
        "SIGNIN_GATEWAY",
        "SIGNIN_ENUMERATION_MODE",
        "STAFF_EMAIL_DOMAINS",
        "STAFF_SIGNIN_URL",
        "LOGIN_FAILURE_URL",
        "SESSION_WARNING_SECONDS",
        # ADR-0006 sessions: a developer's SESSION_BACKEND=db keys must not reach the suite (it
        # runs on the in-process login, set below). Tests that want them set them themselves.
        "SESSION_REFRESH_TOKEN_KEYS",
        "SERVICE_TOKEN_PRIVATE_KEY_PEM",
        "SERVICE_TOKEN_KID",
        "SESSION_COOKIE_PERSISTENT",
        "SESSION_WARNING_SECONDS",
        "USER_SERVICE_URL",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SESSION_BACKEND", "memory")


# The id namespace of the stand-in user rows below (any fixed uuid).
_MOCK_USER_NAMESPACE = uuid.UUID("6f1c2a52-6b0e-4c39-9d4f-6a8c1f3e2b71")


@pytest.fixture(autouse=True)
def _mock_users_without_a_database(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without a database (most of this suite), what the interceptor reads from it is stood in for.

    The interceptor (authz-core) runs on every request of every test and is never replaced: the
    declarations, the sign-in, the deny-by-default and the 401/403/503 paths are all real. Only its
    two database reads are stood in for while ``DATABASE_URL`` is unset: a signed-in caller has a
    user row (a fixed id per email and type), and that user holds every permission code of the
    matrix, so these suites keep testing the handlers and the customer isolation in ``app.access``
    as before. A test that sets ``DATABASE_URL`` gets the real reads: the permission matrix itself
    is tested against PostgreSQL in itests/test_role_matrix_routes.py.
    """
    from app import authz_wiring
    from mckesson_db.permission_matrix import ACTIONS

    real_lookup = authz_wiring.user_uids_by_email
    real_codes = authz_wiring.AppPermissionSource.codes_for

    async def lookup(email: str, user_type: str, idp_user_id: str = "") -> list[uuid.UUID]:
        if os.getenv("DATABASE_URL"):
            return await real_lookup(email, user_type, idp_user_id)
        return [uuid.uuid5(_MOCK_USER_NAMESPACE, f"{user_type}:{email.lower()}")]

    async def codes(self: object, caller: object) -> frozenset[str] | None:
        if os.getenv("DATABASE_URL"):
            return await real_codes(self, caller)  # type: ignore[arg-type]
        return frozenset(ACTIONS)

    monkeypatch.setattr(authz_wiring, "user_uids_by_email", lookup)
    monkeypatch.setattr(authz_wiring.AppPermissionSource, "codes_for", codes)


@pytest.fixture(autouse=True)
def _no_database(monkeypatch: pytest.MonkeyPatch) -> None:
    """Never let a test reach a real database.

    tests/evals/conftest.py loads apps/mckesson-onboard-bff-customer/.env at collection time, so
    a developer's DATABASE_URL would otherwise switch the whole suite from the
    in-memory fixtures to their real Postgres (and write to it). Tests that want
    Postgres opt in by setting DATABASE_URL themselves from TEST_DATABASE_URL.
    """
    monkeypatch.delenv("DATABASE_URL", raising=False)


@pytest.fixture(autouse=True)
def _clear_session_store() -> Iterator[None]:
    """Reset the in-memory onboarding session store between tests.

    _SESSION_STORE and _SUBMISSION_INDEX are process-wide; without this
    autouse reset a session created in one test leaks into the next and
    can produce false-positive or false-negative submission lookups.
    """
    from app.workflow import state_machine

    state_machine._SESSION_STORE.clear()
    state_machine._SUBMISSION_INDEX.clear()
    yield
    state_machine._SESSION_STORE.clear()
    state_machine._SUBMISSION_INDEX.clear()


@pytest.fixture(autouse=True)
def _clear_web_app_url_cache() -> Iterator[None]:
    """Reset the WEB_APP_URL resolution cache between tests.

    `app.routes.onboarding._resolve_web_app_url` is lru_cache'd because
    the env is process-stable in production. Tests that monkeypatch
    WEB_APP_URL need the cache cleared so the new value takes effect;
    we also clear after the test so a cached value doesn't leak into
    the next test's fresh env.
    """
    from app.routes import onboarding

    onboarding._resolve_web_app_url.cache_clear()
    yield
    onboarding._resolve_web_app_url.cache_clear()


@pytest.fixture(autouse=True)
def _reset_customers_store() -> Iterator[None]:
    """Reset the in-memory customer store between tests.

    /validation upserts engine-derived verification records into the
    store, and a few tests poke `_STORE` directly to plant broken
    customer data. Without this autouse reset, that mutated state
    leaks into the next test as a stale fixture overlay.
    """
    from app.data import customers_store

    customers_store.reset()
    yield
    customers_store.reset()


def _mint_mock_token(email: str = "qa@example.test") -> str:
    now = int(time.time())
    claims = {
        "iss": "https://mock.okta.example/oauth2/default",
        "sub": f"user-{email.split('@')[0]}",
        "aud": "api://default",
        "exp": now + 3600,
        "iat": now,
        "groups": ["onboarding:user"],
        "email": email,
        "org_id": "org-mock-001",
    }
    return jwt.encode(claims, _MOCK_JWT_SECRET, algorithm="HS256")


@pytest.fixture
def mock_jwt_headers() -> dict[str, str]:
    """Authorization header for routes that depend on `CurrentUser`."""
    return {"Authorization": f"Bearer {_mint_mock_token()}"}


@pytest.fixture
def mock_other_user_headers() -> dict[str, str]:
    """Authorization header for a second mock user — used by tests
    asserting cross-user 404 (not 403) ownership semantics."""
    return {"Authorization": f"Bearer {_mint_mock_token('qa-other@example.test')}"}


@pytest.fixture
def patch_business_info():
    """Mutate a stored customer's `business_info` fields in place for a test.

    The customer store's public API only exposes deep-copy reads —
    tests that need to plant broken data so a downstream route sees
    it (engine emits missing_required_field, etc.) have to reach
    into `customers_store._STORE` directly. This fixture isolates
    that coupling: callers do `patch_business_info(id, dea=None)`
    instead of poking the private dict at every test site.

    Coupling flagged in code review; H1 should replace the private
    poke with a public testing seam (e.g. an `update_for_test`
    method on the store) once the in-memory data layer is replaced.
    """

    from app.data import customers_store

    def _patch(customer_id: str, **business_info_overrides: Any) -> None:
        customers_store._ensure_seeded()
        record = customers_store._STORE[customer_id]
        for key, value in business_info_overrides.items():
            setattr(record.business_info, key, value)

    return _patch


@pytest.fixture(autouse=True)
def _default_mock_llm_exception_resolution(
    monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    """Default-mock the /onboarding/save LLM exception path, so no test makes a real Claude call.

    A test that asserts on LLM-resolved responses installs its own `@patch(...)`, which overrides
    this. The live evals call the loop directly and are left alone.
    """
    if "evals" in request.node.nodeid:
        return
    from app.routes import onboarding as onboarding_route

    def _fail_offline(*_args: Any, **_kwargs: Any) -> Any:
        raise anthropic.APIConnectionError(
            request=httpx.Request("POST", "https://api.anthropic.com/v1/messages")
        )

    monkeypatch.setattr(onboarding_route, "evaluate_exception_via_loop", _fail_offline)
