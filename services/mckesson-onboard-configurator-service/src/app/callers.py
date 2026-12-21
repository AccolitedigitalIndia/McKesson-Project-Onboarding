"""The services that may call this one, by the name their key carries.

Each has its own key (``CONFIGURATOR_SERVICE_TOKENS``, sent as ``X-Service-Token``) and each route
names the callers it admits (``@trusted_service_for``), so a key taken from one caller opens only
that caller's routes (403 ``service_not_allowed`` on any other).
"""

from __future__ import annotations

BFF_INTERNAL = "bff-internal"  # the staff app's pass-through: acts for a person (the Configurator)
WORKFLOW_RUNNER = (
    "workflow-runner"  # the engine: reads the definitions it runs, no person behind it
)

KNOWN_CALLERS = frozenset({BFF_INTERNAL, WORKFLOW_RUNNER})
