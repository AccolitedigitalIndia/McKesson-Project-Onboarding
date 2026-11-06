# MCP server (onboard-mcp): constrained tools for Claude, over MCP streamable HTTP
# (JSON-RPC 2.0 via POST /mcp). Calls the rule service and the fact catalog service.
from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Response

from . import __version__
from .clients import ServiceClient
from .config import Settings, get_settings
from .context import Actor, ActorMiddleware, current_actor
from .errors import BackendError
from .server import build_mcp
from .tools import OnboardTools


def create_app(settings: Settings | None = None, tools: OnboardTools | None = None) -> FastAPI:
    s = settings or get_settings()
    rules = ServiceClient(s.rule_service_url, s.timeout_s, "rule service")
    if tools is None:
        catalog = ServiceClient(s.catalog_service_url, s.timeout_s, "fact catalog service")

        def actor() -> Actor | None:  # the caller's header, else the local-dev default
            return current_actor() or (Actor(s.default_actor, s.default_role)
                                       if s.default_actor else None)

        tools = OnboardTools(rules, catalog, actor)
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
        except BackendError:
            dep, response.status_code = "unreachable", 503
        return {"status": "ok" if dep == "ok" else "degraded", "version": __version__,
                "rule_service": dep}

    app.mount("/", mcp_app)  # after the routes above: "/" would otherwise swallow them
    app.add_middleware(ActorMiddleware)
    return app


app = create_app()
