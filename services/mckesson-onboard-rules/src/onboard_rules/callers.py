"""The services that may call this one, by the name their key carries.

Each has its own key (``ONBOARD_RULES_TOKENS``, sent as ``X-Service-Token``) and each route names
the callers it admits (``@trusted_service_for``), so a key taken from one caller opens only that
caller's routes (403 ``service_not_allowed`` on any other).
"""

from __future__ import annotations

ONBOARD_MCP = "onboard-mcp"  # the MCP server the rule-editor plugin talks to
BFF_INTERNAL = "bff-internal"  # the staff app's pass-through (for the rules screens, when built)

KNOWN_CALLERS = frozenset({ONBOARD_MCP, BFF_INTERNAL})
CALLERS = (ONBOARD_MCP, BFF_INTERNAL)
