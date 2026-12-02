"""Application factory.

Internal-only service: nothing here is called by a browser; a BFF
(`apps/bff-customer`, `apps/bff-internal`) reaches it over the private network.

Startup order (lifespan):
  1. load Settings  — fails fast if the Okta secrets cannot be read from Key Vault
  2. configure logging
  3. create the Okta client (with the cold-storage archive when OKTA_ARCHIVE_ENABLED) and the
     user-service client and put them on `app.state`
The user-service is not contacted at startup; `/health` reports 503 until it answers.

This service has no database: `onboard.user` belongs to the user-service, which this service
calls over HTTP.
"""

from __future__ import annotations

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from okta_client import ExchangeSink, OktaOAuthTokenProvider, OktaUsersApiClient, RetryPolicy
from onboard_logging import CorrelationMiddleware, configure_logging, get_logger, init_telemetry

from app import __version__, demo_print
from app.config import Settings, get_settings
from app.okta_archive import BlobExchangeArchive
from app.routes.health import router as health_router
from app.routes.invitations import router as invitations_router
from app.user_service import UserServiceClient

log = get_logger(__name__)

# Probe paths whose success is not logged (CorrelationMiddleware demotes them to DEBUG).
_QUIET_PATHS = ("/health", "/healthz", "/livez")


def create_app(
    settings: Settings | None = None,
    okta_transport: httpx.AsyncBaseTransport | None = None,
    user_service_transport: httpx.AsyncBaseTransport | None = None,
    exchange_sink: ExchangeSink | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        resolved = settings or get_settings()
        # onboard_logging reads these from the environment (ADR-0005); bridge the service's
        # settings so a `.env` value (which pydantic-settings reads without exporting) still counts.
        os.environ.setdefault("SERVICE_NAME", resolved.service_name)
        os.environ.setdefault("ENVIRONMENT", resolved.environment)
        os.environ.setdefault("APP_VERSION", __version__)
        os.environ.setdefault(
            "LOG_FORMAT", "console" if resolved.log_format == "pretty" else "json"
        )
        configure_logging(resolved.log_level)
        app.state.settings = resolved
        user_service = UserServiceClient.from_config(
            base_url=resolved.user_service_url,
            timeout_seconds=resolved.user_service_timeout_seconds,
            transport=user_service_transport,
            service_token=(
                resolved.user_service_token.get_secret_value()
                if resolved.user_service_token
                else None
            ),
        )
        app.state.user_service = user_service
        archive: BlobExchangeArchive | None = None
        sink = exchange_sink
        if sink is None and resolved.okta_archive_enabled:
            assert resolved.okta_archive_account_url is not None  # noqa: S101 - validated
            archive = BlobExchangeArchive(
                account_url=resolved.okta_archive_account_url,
                container=resolved.okta_archive_container,
                tier=resolved.okta_archive_blob_tier,
                queue_size=resolved.okta_archive_queue_size,
            )
            archive.start()
            sink = archive
            log.info(
                "okta_archive_enabled",
                container=resolved.okta_archive_container,
                tier=resolved.okta_archive_blob_tier,
            )
        token_http: httpx.AsyncClient | None = None
        token_provider: OktaOAuthTokenProvider | None = None
        if resolved.okta_auth_method == "oauth":
            # The service app: a private key signs a client assertion, Okta answers with a
            # short-lived access token limited to the granted scopes.
            assert resolved.okta_client_id is not None  # noqa: S101 - validated
            assert resolved.okta_private_key is not None  # noqa: S101 - validated
            token_http = httpx.AsyncClient(
                timeout=resolved.okta_timeout_seconds, transport=okta_transport
            )
            token_provider = OktaOAuthTokenProvider(
                token_http,
                org_url=resolved.okta_org_url,
                client_id=resolved.okta_client_id,
                private_key=resolved.okta_private_key.get_secret_value(),
                scopes=resolved.okta_scope_list,
                key_id=resolved.okta_key_id,
                algorithm=resolved.okta_signing_alg,
            )
        log.info("okta_auth_configured", method=resolved.okta_auth_method)
        okta = OktaUsersApiClient.from_config(
            org_url=resolved.okta_org_url,
            api_token=(
                resolved.okta_api_token.get_secret_value() if resolved.okta_api_token else None
            ),
            token_provider=token_provider,
            timeout_seconds=resolved.okta_timeout_seconds,
            response_log_file=resolved.okta_response_log_file,
            exchange_sink=sink,
            transport=okta_transport,
            retry=RetryPolicy(
                max_retries=resolved.okta_max_retries,
                max_total_wait=resolved.okta_retry_max_total_seconds,
            ),
        )
        app.state.okta = okta
        if resolved.demo_print_enabled:
            demo_print.install(okta)  # DEMO ONLY: remove with app/demo_print.py after the demo
            log.warning("demo_print_enabled", what="okta_create_user_response")
        log.info("startup", version=__version__, environment=resolved.environment)
        try:
            yield
        finally:
            await user_service.aclose()
            await okta.aclose()
            if token_http is not None:
                await token_http.aclose()
            if archive is not None:
                await archive.aclose()  # after the last Okta call: uploads what is still queued
            log.info("shutdown")

    app = FastAPI(title="Invitation Service", version=__version__, lifespan=lifespan)

    # Request id / traceparent, one `request_completed` line per request, and the standard
    # error envelope for unhandled errors all come from the shared middleware.
    app.add_middleware(CorrelationMiddleware, quiet_paths=_QUIET_PATHS)
    init_telemetry(app)  # no-op export unless OTEL_EXPORTER_OTLP_ENDPOINT is set

    app.include_router(health_router)
    app.include_router(invitations_router)
    return app


app = create_app()
