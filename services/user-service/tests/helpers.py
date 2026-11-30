"""Shared test values. The service refuses to run without a service token, so tests that build
``Settings`` by hand use this one (and send it where a trusted route is called)."""

from __future__ import annotations

from typing import Any

from app.config import MIN_TOKEN_LENGTH, Settings

TEST_SERVICE_TOKEN = "test-service-token-" + "x" * MIN_TOKEN_LENGTH
SERVICE_HEADERS = {"x-service-token": TEST_SERVICE_TOKEN}


def make_settings(database_url: str = "postgresql://u:p@localhost:1/none", **kw: Any) -> Settings:
    """``Settings`` with the test service token (override with ``service_token=...``)."""
    kw.setdefault("service_token", TEST_SERVICE_TOKEN)
    return Settings(database_url=database_url, **kw)
