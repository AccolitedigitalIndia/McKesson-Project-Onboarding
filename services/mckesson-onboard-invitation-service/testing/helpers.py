"""Shared test types."""

from __future__ import annotations

from collections.abc import Callable

from app.config import Settings

SettingsFactory = Callable[..., Settings]
