"""Customer sign-in behind the app's own screens (email -> password -> email code)."""

from __future__ import annotations

import os

from app.auth import is_development_env
from app.logging import get_logger
from app.signin.activation_router import build_activation_router
from app.signin.config import SigninConfig, ensure_okta_js_compatible, load_signin_config
from app.signin.gateway import IdentityGateway
from app.signin.okta_idx_gateway import OktaIdxGateway
from app.signin.okta_js_recovery_router import build_okta_js_recovery_router
from app.signin.okta_js_router import build_okta_js_router
from app.signin.passkey_replacement import (
    PasskeyReplacer,
    build_okta_client,
    load_admin_settings,
    replacement_disabled_on_purpose,
    required_amr,
)
from app.signin.recovery_router import build_recovery_router
from app.signin.router import SigninState, build_signin_router
from app.signin.transactions import InMemoryTransactionStore
from auth_core.session_login import ConfigError
from fastapi import FastAPI

logger = get_logger(__name__)


def _gateway_from_env(cfg: SigninConfig) -> IdentityGateway | None:
    if os.getenv("SIGNIN_GATEWAY", "").strip().lower() == "mock":
        # Local only (MockGateway.from_env refuses anything but ENVIRONMENT=local).
        from app.mock.gateway import MockGateway

        logger.warning("mock_signin_enabled", reason="SIGNIN_GATEWAY=mock (local only)")
        return MockGateway.from_env()
    if cfg.transport == "okta_js":
        # The browser drives Okta (okta-auth-js); the gateway is only a stand-in so the
        # attempt state exists. The gateway-driven routes fail into the 3.14 screen, except the
        # lost-passkey replacement (3.12), which runs through the Management API when the
        # OKTA_ADMIN_* service app is configured.
        admin = load_admin_settings()
        if admin is None:
            if not is_development_env() and not replacement_disabled_on_purpose():
                # Off by accident is worse than not booting: a lost passkey would silently skip
                # the offer. Say so on purpose with PASSKEY_REPLACEMENT_DISABLED=true.
                raise ConfigError(
                    "OKTA_ADMIN_ORG_URL, OKTA_ADMIN_CLIENT_ID and OKTA_ADMIN_PRIVATE_KEY must be "
                    "set with SIGNIN_TRANSPORT=okta_js outside ENVIRONMENT=local, or set "
                    "PASSKEY_REPLACEMENT_DISABLED=true to run without the lost-passkey offer"
                )
            logger.warning(
                "passkey_replacement_disabled",
                on_purpose=replacement_disabled_on_purpose(),
                reason="OKTA_ADMIN_* not set; a lost passkey signs in without the 3.12 offer",
            )
            return OktaIdxGateway()
        # Refuse a weak LOST_PASSKEY_REQUIRED_AMR now, and show the factors in force.
        factors = required_amr()
        logger.info("passkey_replacement_enabled", required_amr=list(factors))
        return OktaIdxGateway(PasskeyReplacer(build_okta_client(admin), rp_id=admin.rp_id))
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
    # Fail fast at boot (settings are injected in tests, else read from the same env as startup).
    login = getattr(app.state, "session_login", None)
    settings = getattr(login, "settings", None)
    dpop = (
        settings.dpop_enabled
        if settings is not None
        else os.getenv("OKTA_DPOP_ENABLED", "false").lower() == "true"
    )
    ensure_okta_js_compatible(cfg, dpop_enabled=dpop)
    active = gateway or _gateway_from_env(cfg)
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
        app.include_router(build_okta_js_recovery_router())
    app.include_router(build_activation_router())
    app.include_router(build_recovery_router())


__all__ = ["SigninState", "install_signin"]
