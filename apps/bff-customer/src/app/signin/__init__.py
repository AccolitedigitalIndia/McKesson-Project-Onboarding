"""Customer sign-in behind the app's own screens (email -> password -> email code)."""

from __future__ import annotations

import os

from app.logging import get_logger
from app.signin.activation_router import build_activation_router
from app.signin.config import SigninConfig, load_signin_config
from app.signin.gateway import IdentityGateway
from app.signin.mock_gateway import MockGateway
from app.signin.okta_idx_gateway import OktaIdxGateway
from app.signin.okta_js_router import build_okta_js_router
from app.signin.recovery_router import build_recovery_router
from app.signin.router import SigninState, build_signin_router
from app.signin.transactions import InMemoryTransactionStore
from auth_core.session_login import signin_gateway
from fastapi import FastAPI

logger = get_logger(__name__)


def _gateway_from_env() -> IdentityGateway | None:
    if signin_gateway() == "mock":
        return MockGateway.from_env()
    if os.getenv("SIGNIN_TRANSPORT", "gateway").strip().lower() == "okta_js":
        # The browser drives Okta (okta-auth-js); the gateway is only a stand-in so the
        # attempt state exists. The gateway-driven routes fail into the 3.14 screen.
        return OktaIdxGateway()
    # The Okta IDX gateway is a placeholder (okta_idx_gateway.py). Until it is
    # built, /auth/signin/* answers 503 instead of running a gateway that can
    # only fail. Return OktaIdxGateway() here once it is implemented.
    logger.warning(
        "custom_signin_disabled",
        reason="Okta IDX gateway not implemented; /auth/signin/* returns 503",
    )
    return None


def install_signin(
    app: FastAPI,
    *,
    config: SigninConfig | None = None,
    gateway: IdentityGateway | None = None,
) -> None:
    """Mount /auth/signin/*. `config` and `gateway` are for tests."""
    cfg = config or load_signin_config()
    active = gateway or _gateway_from_env()
    # Kept even without a gateway: staff domain discovery on the email screen
    # does not need the customer identity provider.
    app.state.signin_config = cfg
    app.state.signin = (
        SigninState(
            config=cfg,
            gateway=active,
            transactions=InMemoryTransactionStore(cfg.transaction_ttl_seconds),
        )
        if active is not None
        else None
    )
    app.include_router(build_signin_router())
    if cfg.transport == "okta_js":
        app.include_router(build_okta_js_router())
    app.include_router(build_activation_router())
    app.include_router(build_recovery_router())


__all__ = ["SigninState", "install_signin"]
