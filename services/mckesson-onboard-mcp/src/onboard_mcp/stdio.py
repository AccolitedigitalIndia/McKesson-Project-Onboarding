"""Run onboard-mcp over stdio, for clients that start the server themselves (Claude Desktop).

    PYTHONPATH=services/mckesson-onboard-mcp/src python -m onboard_mcp.stdio

Same tools as the HTTP server. There is no HTTP request to carry an identity, so the actor comes
from ONBOARD_MCP_DEFAULT_ACTOR (a user uid), which is allowed only with ENVIRONMENT=local. stdout is
the protocol channel: never print().
"""

from __future__ import annotations

import logging
import sys

from mckesson_logging import configure_logging

from .clients import ServiceClient
from .config import get_settings
from .context import Actor
from .server import build_mcp
from .tools import OnboardTools


def _log_to_stderr() -> None:
    """The shared logging writes to stdout, which here is the protocol channel: move it."""
    configure_logging()
    for handler in logging.getLogger().handlers:
        if isinstance(handler, logging.StreamHandler) and handler.stream is sys.stdout:
            handler.setStream(sys.stderr)


def main() -> None:
    _log_to_stderr()
    s = get_settings()
    rules = ServiceClient(s.rule_service_url, s.timeout_s, "rule service", s.service_key)
    catalog = ServiceClient(
        s.catalog_service_url, s.timeout_s, "fact catalog service", s.catalog_service_key
    )

    def actor() -> Actor | None:
        return Actor(s.default_actor) if s.default_actor else None

    build_mcp(OnboardTools(rules, catalog, actor), s).run(transport="stdio")


if __name__ == "__main__":
    main()
