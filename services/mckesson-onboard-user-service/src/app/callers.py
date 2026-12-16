"""The services that may call this one, by the name their credential carries.

Each has its own key (``USER_SERVICE_TOKENS``) and each route names the callers it admits
(``@trusted_service_for``), so a key taken from one service opens only that service's routes.
"""

from __future__ import annotations

BFF_INTERNAL = "bff-internal"  # the staff app's admin pass-through (roles, permissions, access)
INVITATION_SERVICE = "invitation-service"  # invites a customer user and records the Okta id
BFF_CUSTOMER = "bff-customer"  # records what Okta reports: email bounces, lifecycle events
WORKFLOW_RUNNER = (
    "workflow-runner"  # makes the customer tenant and primary contact of an onboarding
)

KNOWN_CALLERS = frozenset({BFF_INTERNAL, INVITATION_SERVICE, BFF_CUSTOMER, WORKFLOW_RUNNER})
