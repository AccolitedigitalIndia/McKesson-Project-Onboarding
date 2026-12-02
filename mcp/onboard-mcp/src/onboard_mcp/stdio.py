"""Run onboard-mcp over stdio, for clients that start the server themselves (Claude Desktop).

    PYTHONPATH=mcp/onboard-mcp/src python -m onboard_mcp.stdio

Same tools as the HTTP server. There is no HTTP request to carry an identity, so the actor comes
from ONBOARD_MCP_DEFAULT_ACTOR / ONBOARD_MCP_DEFAULT_ROLE. stdout is the protocol channel: never print().
"""

from __future__ import annotations

from .clients import ServiceClient
from .config import get_settings
from .context import Actor
from .server import build_mcp
from .tools import OnboardTools


def main() -> None:
    s = get_settings()
    rules = ServiceClient(s.rule_service_url, s.timeout_s, "rule service")
    catalog = ServiceClient(s.catalog_service_url, s.timeout_s, "fact catalog service")

    def actor() -> Actor | None:
        return Actor(s.default_actor, s.default_role) if s.default_actor else None

    build_mcp(OnboardTools(rules, catalog, actor), s).run(transport="stdio")


if __name__ == "__main__":
    main()
