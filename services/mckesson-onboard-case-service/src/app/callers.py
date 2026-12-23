"""The services that may call this one, by the name their credential carries.

Each has its own key (``CASE_SERVICE_TOKENS``) and each route names the callers it admits
(``@trusted_service_for``), so a key taken from one service opens only that service's routes.
"""

from __future__ import annotations

WORKFLOW_RUNNER = "workflow-runner"  # runs the onboarding: creates and fills the case, reads the
# current onboarding settings
BFF_INTERNAL = "bff-internal"  # the staff API: the onboarding settings admin routes (and the read)

KNOWN_CALLERS = frozenset({WORKFLOW_RUNNER, BFF_INTERNAL})
