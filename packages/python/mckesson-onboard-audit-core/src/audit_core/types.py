"""The shapes the decorator, the writer and the export share."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

ACTIONS = frozenset(
    {"create", "update", "delete", "status_change", "override", "approve", "publish"}
)


@dataclass(frozen=True)
class Actor:
    """Who caused the change: a person (``user_uid``) and/or the calling service. Never a name,
    an email or a token."""

    user_uid: uuid.UUID | None
    service: str | None
    idp_user_id: str | None = None
    session_uid: uuid.UUID | None = None


@dataclass(frozen=True)
class AuditRecord:
    action: str
    entity_type: str
    actor: Actor
    entity_uid: str | None = None
    case_ref: str | None = None
    tenant_uid: uuid.UUID | None = None
    old_values: dict[str, Any] | None = None
    new_values: dict[str, Any] | None = None
    changed_fields: list[str] = field(default_factory=list)
    rule_version: str | None = None
    reason: str | None = None
    request_id: str | None = None
    route: str | None = None


@dataclass(frozen=True)
class AuditContext:
    """What a route's resolvers (``entity_uid``, ``case_ref``, ``reason`` ...) can look at: the
    handler's arguments by name, the entity before and after, and what the handler returned."""

    kwargs: dict[str, Any]
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    result: object = None
