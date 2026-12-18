"""Settings a test needs to build the app: the services the runner calls (it refuses to start
without them, and has no quiet fallback to an address nobody answers)."""

from __future__ import annotations

SERVICES = {
    "case_service_url": "http://case-service:8006",
    "case_service_token": "c" * 24,
    "user_service_url": "http://user-service:8003",
    "user_service_token": "u" * 24,
}

# The same four as environment variables, for a test that builds ``get_settings()``.
SERVICE_ENV = {
    "CASE_SERVICE_URL": SERVICES["case_service_url"],
    "CASE_SERVICE_TOKEN": "case-service-key-0123456789-abcdef",
    "USER_SERVICE_URL": SERVICES["user_service_url"],
    "USER_SERVICE_TOKEN": "user-service-key-0123456789-abcdef",
}
