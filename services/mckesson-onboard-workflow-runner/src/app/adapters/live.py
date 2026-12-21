"""The systems called for real. Built once at start-up from the settings, handed to the factory."""

from __future__ import annotations

from dataclasses import dataclass

from app.adapters.npi.connector import NpiConnector


@dataclass(frozen=True)
class LiveAdapters:
    npi: NpiConnector | None = None
