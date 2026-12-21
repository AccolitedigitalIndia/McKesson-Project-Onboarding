"""The services that may call this one, by the name their key carries.

Each has its own key (``WORKFLOW_RUNNER_TOKENS``, sent as ``X-Service-Token``) and each route
names the callers it admits (``@trusted_service_for``), so a key taken from one caller opens only
that caller's routes (403 ``service_not_allowed`` on any other).
"""

from __future__ import annotations

BFF_INTERNAL = "bff-internal"  # the staff app's pass-through: acts for a person, sends their scope
EVENT_SOURCE = "event-source"  # Salesforce, Okta, adapters: system events, no person behind them

TIMER_LISTENER = "timer-listener"  # delivers a timer the runner recorded: no other event
BFF_CUSTOMER = "bff-customer"  # the customer app's BFF: reports an invitation bounce, nothing else

KNOWN_CALLERS = frozenset({BFF_INTERNAL, EVENT_SOURCE, TIMER_LISTENER, BFF_CUSTOMER})
