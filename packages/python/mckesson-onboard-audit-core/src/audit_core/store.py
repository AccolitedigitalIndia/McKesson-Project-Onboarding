"""The audit store: add a record, read a history. Nothing here changes or deletes a row (the
database refuses that too: migration AUDIT_0001)."""

from __future__ import annotations

import time
import uuid
from collections.abc import Mapping
from typing import Any

from mckesson_db.access import TenantScope
from mckesson_logging import get_logger
from sqlalchemy import Column, ColumnElement, MetaData, Table, Text, select, true
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, TIMESTAMP, UUID
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from audit_core.types import AuditRecord

log = get_logger(__name__)

# A table object of its own, apart from the ORM base of the onboard schema: the table is created by
# the migration and is not one of the onboard models.
_metadata = MetaData(schema="audit")
audit_log = Table(
    "audit_log",
    _metadata,
    Column("uid", UUID(as_uuid=True), primary_key=True),
    Column("occurred_at", TIMESTAMP(timezone=True)),
    Column("action", Text),
    Column("entity_type", Text),
    Column("entity_uid", Text),
    Column("case_ref", Text),
    Column("tenant_uid", UUID(as_uuid=True)),
    Column("actor_uid", UUID(as_uuid=True)),
    Column("actor_service", Text),
    Column("idp_user_id", Text),
    Column("session_uid", UUID(as_uuid=True)),
    Column("old_values", JSONB),
    Column("new_values", JSONB),
    Column("changed_fields", ARRAY(Text)),
    Column("rule_version", Text),
    Column("reason", Text),
    Column("request_id", Text),
    Column("route", Text),
)


class AuditWriteError(Exception):
    """The record could not be stored."""


async def add_record(session: AsyncSession, record: AuditRecord) -> uuid.UUID:
    """Insert one record on ``session`` (the caller commits) and return its uid."""
    uid = uuid.uuid4()
    await session.execute(
        audit_log.insert().values(
            uid=uid,
            action=record.action,
            entity_type=record.entity_type,
            entity_uid=record.entity_uid,
            case_ref=record.case_ref,
            tenant_uid=record.tenant_uid,
            actor_uid=record.actor.user_uid,
            actor_service=record.actor.service,
            idp_user_id=record.actor.idp_user_id,
            session_uid=record.actor.session_uid,
            old_values=record.old_values,
            new_values=record.new_values,
            changed_fields=record.changed_fields,
            rule_version=record.rule_version,
            reason=record.reason,
            request_id=record.request_id,
            route=record.route,
        )
    )
    return uid


async def write_record(
    target: AsyncSession | async_sessionmaker[AsyncSession] | None, record: AuditRecord
) -> None:
    """Store ``record`` and commit it. ``target`` is the request's own session (the connection it
    already holds is used, so the request needs no second one), or a session factory (a transaction
    of its own). Raises ``AuditWriteError`` when the store refuses it or is unreachable, or there is
    no ``target`` (logged here; the caller decides what the client is told)."""
    started = time.perf_counter()
    if target is None:
        log.error("audit_record_failed", outcome="failure", reason="no_session_factory")
        raise AuditWriteError("the app has no session_factory")
    try:
        if isinstance(target, AsyncSession):
            try:
                uid = await add_record(target, record)
                await target.commit()
            except BaseException:
                await target.rollback()  # leave the request's session clean
                raise
        else:
            async with target() as session, session.begin():
                uid = await add_record(session, record)
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        log.error(
            "audit_record_failed",
            outcome="failure",
            entity_type=record.entity_type,
            action=record.action,
            duration_ms=round((time.perf_counter() - started) * 1000),
            error_type=type(exc).__name__,
            sqlstate=getattr(getattr(exc, "orig", None), "sqlstate", None),
        )
        raise AuditWriteError from exc
    log.info(
        "audit_record_written",
        outcome="success",
        audit_uid=str(uid),
        entity_type=record.entity_type,
        entity_uid=record.entity_uid,
        action=record.action,
        duration_ms=round((time.perf_counter() - started) * 1000),
    )


def _row(row: Mapping[Any, Any]) -> dict[str, Any]:
    out = dict(row)
    out["changed_fields"] = list(out["changed_fields"] or [])
    return out


def _in_scope(scope: TenantScope) -> ColumnElement[bool]:
    """The rows of the tenants ``scope`` allows (ADR-0008). An empty scope sees nothing, and a row
    with no tenant is seen only by the super tenant (``everything``): never read "no tenant" as
    "no filter"."""
    if scope.everything:
        return true()
    return audit_log.c.tenant_uid.in_(scope.tenant_uids)


async def case_history(
    session: AsyncSession, case_ref: str, *, scope: TenantScope, limit: int | None = None
) -> list[dict[str, Any]]:
    """Every record of one case that ``scope`` may see, in time order (oldest first, ties by uid):
    status changes, overrides and updates alike (MPL-1184 AC6). ``scope`` is required."""
    query = (
        select(audit_log)
        .where(audit_log.c.case_ref == case_ref, _in_scope(scope))
        .order_by(audit_log.c.occurred_at, audit_log.c.uid)
    )
    if limit is not None:
        query = query.limit(limit)
    return [_row(r) for r in (await session.execute(query)).mappings().all()]


async def entity_history(
    session: AsyncSession,
    entity_type: str,
    entity_uid: str,
    *,
    scope: TenantScope,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Every record of one entity (a user, a task ...) that ``scope`` may see, in time order."""
    query = (
        select(audit_log)
        .where(
            audit_log.c.entity_type == entity_type,
            audit_log.c.entity_uid == entity_uid,
            _in_scope(scope),
        )
        .order_by(audit_log.c.occurred_at, audit_log.c.uid)
    )
    if limit is not None:
        query = query.limit(limit)
    return [_row(r) for r in (await session.execute(query)).mappings().all()]
