"""Importing a processor module registers it. List every processor module here."""

from app.okta_events.processors import password_set

__all__ = ["password_set"]
