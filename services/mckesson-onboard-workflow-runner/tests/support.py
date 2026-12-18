"""Settings a test needs to build the app: the services the runner calls (it refuses to start
without them, and has no quiet fallback to an address nobody answers)."""

from __future__ import annotations

SERVICES = {
    "case_service_url": "http://case-service:8006",
    "case_service_token": "c" * 24,
    "user_service_url": "http://user-service:8003",
    "user_service_token": "u" * 24,
}
