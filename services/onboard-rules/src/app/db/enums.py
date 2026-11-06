"""Status values for the rules store.

These mirror the CHECK constraints in alembic/versions/0001_rules_tables.py.
The models build their CHECK expressions from these enums, and a test compares
them with the constraints in the database, so the two cannot drift apart.
"""

from __future__ import annotations

from enum import StrEnum


class RuleStatus(StrEnum):
    DRAFT = "draft"
    VALIDATED = "validated"
    SUBMITTED = "submitted"
    APPROVED = "approved"
    EFFECTIVE = "effective"
    SUPERSEDED = "superseded"


class DraftStatus(StrEnum):
    DRAFT = "draft"
    VALIDATED = "validated"
    SUBMITTED = "submitted"


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class Decision(StrEnum):
    APPROVED = "approved"
    REJECTED = "rejected"
