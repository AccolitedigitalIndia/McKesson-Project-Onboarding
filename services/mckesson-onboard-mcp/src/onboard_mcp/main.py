# MCP server (onboard-mcp): constrained tools for Claude, over MCP streamable HTTP
# (JSON-RPC 2.0 via POST /mcp). Calls the rule service and the fact catalog service.
from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Response
from mckesson_logging import CorrelationMiddleware, configure_logging, get_logger

from . import __version__
from .clients import ServiceClient
from .config import Settings, get_settings
from .context import (
    Actor,
    ActorMiddleware,
    BearerAuthMiddleware,
    BodyLimitMiddleware,
    current_actor,
)
from .errors import BackendError
from .server import build_mcp
from .tools import OnboardTools

configure_logging()
log = get_logger(__name__)


def create_app(settings: Settings | None = None, tools: OnboardTools | None = None) -> FastAPI:
    s = settings or get_settings()
    rules = ServiceClient(s.rule_service_url, s.timeout_s, "rule service", s.service_key)
    if tools is None:
        catalog = ServiceClient(
            s.catalog_service_url, s.timeout_s, "fact catalog service", s.catalog_service_key
        )

        def actor() -> Actor | None:  # the caller's header, else the local-dev default
            return current_actor() or (Actor(s.default_actor) if s.default_actor else None)

        tools = OnboardTools(rules, catalog, actor)
    if not (s.client_token or s.client_tokens):  # only reachable with ENVIRONMENT=local (config)
        log.warning("client_auth_disabled", reason="no client credential set (local only)")
    mcp = build_mcp(tools, s)
    mcp_app = mcp.streamable_http_app()  # creates mcp.session_manager; serves POST /mcp

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        async with mcp.session_manager.run():
            yield

    app = FastAPI(title="Onboard MCP Server", version=__version__, lifespan=lifespan)

    @app.get("/health", tags=["health"], summary="Health check")
    async def health(response: Response) -> dict[str, str]:
        try:
            await rules.request("GET", "/health")
            dep = "ok"
        except BackendError as exc:
            log.warning("health_check_failed", dependency="rule service", code=exc.code)
            dep, response.status_code = "unreachable", 503
        return {
            "status": "ok" if dep == "ok" else "degraded",
            "version": __version__,
            "rule_service": dep,
        }

    app.mount("/", mcp_app)  # after the routes above: "/" would otherwise swallow them
    # Last added is outermost: correlation, body limit, client token, then the actor header.
    app.add_middleware(ActorMiddleware)
    app.add_middleware(BearerAuthMiddleware, token=s.client_token, tokens=s.client_tokens)
    app.add_middleware(BodyLimitMiddleware)
    app.add_middleware(CorrelationMiddleware)
    return app


def __getattr__(name: str) -> object:
    """`app` for `uvicorn onboard_mcp.main:app`: built on first access (reads the environment)."""
    if name == "app":
        built = create_app()
        globals()["app"] = built
        return built
    raise AttributeError(name)
