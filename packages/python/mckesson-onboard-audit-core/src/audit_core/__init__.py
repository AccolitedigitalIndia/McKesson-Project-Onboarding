"""The audit store (MPL-1184): record what changed, who changed it and when, by decorating a route.

See ``decorator.audited``. The table is ``audit.audit_log`` (migration AUDIT_0001): it can only be
added to.
"""

from audit_core.actor import resolve_actor
from audit_core.check import AuditConfigError, assert_audited_routes_declared
from audit_core.decorator import audited
from audit_core.diff import changed_fields, snapshot
from audit_core.store import (
    AuditWriteError,
    add_record,
    audit_log,
    case_history,
    entity_history,
    write_record,
)
from audit_core.types import ACTIONS, Actor, AuditContext, AuditRecord

__all__ = [
    "ACTIONS",
    "Actor",
    "AuditConfigError",
    "AuditContext",
    "AuditRecord",
    "AuditWriteError",
    "add_record",
    "assert_audited_routes_declared",
    "audit_log",
    "audited",
    "case_history",
    "changed_fields",
    "entity_history",
    "resolve_actor",
    "snapshot",
    "write_record",
]
