"""``@audited``: record what a route changed, who changed it and when, by decorating the route.

    @router.patch("/{uid}", response_model=UserOut)
    @trusted_service_for(BFF_INTERNAL)
    @audited(entity="user", action="update", load=load_user, redact_fields=("email",))
    async def update_user(uid: UUID, body: UserUpdate, service: Service) -> object: ...

The decorator runs ``load`` (an async or plain function that gets the route's own arguments by
name, and returns the entity as a model, a mapping or ``None``) before and after the handler,
compares the two snapshots, and writes one row to ``audit.audit_log`` when the handler succeeded
and something changed. Nothing is written when the handler raises.

The row is written in its own transaction, after the handler has committed (the repositories
commit for themselves). If it cannot be made or stored, the client gets a 503
``audit_unavailable`` that says the change WAS made, and ``audit_record_failed`` is logged at
ERROR with the entity: a retry of the request does not write the missing row (the change is
already there), so that log line is the only trace. Not built: writing the row in the handler's
own transaction, which would close this gap.

Two requests that change the same entity at the same moment can each be recorded with the other's
field changes: the before and the after are read outside the handler's transaction.
"""

from __future__ import annotations

import functools
import inspect
import typing
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import HTTPException, Request
from mckesson_logging import get_logger
from starlette.responses import Response

from audit_core.actor import resolve_actor
from audit_core.diff import changed_fields, redact, snapshot
from audit_core.store import AuditWriteError, write_record
from audit_core.types import ACTIONS, Actor, AuditContext, AuditRecord

log = get_logger(__name__)

SPEC_ATTRIBUTE = "__audit_spec__"
REQUEST_PARAMETER = "audit_request__"

# What the client is told. The first one means the change was NOT made; the second that it WAS.
NOT_MADE = "audit_unavailable: the change was not made"
MADE_NOT_RECORDED = "audit_unavailable: the change was made but could not be recorded"

Resolver = str | Callable[[AuditContext], Any] | None
Loader = Callable[..., Any]


class AuditSpec:
    def __init__(self, entity: str, action: str) -> None:
        self.entity = entity
        self.action = action


class _Spec:
    """Everything ``audited`` was given, for building a record."""

    def __init__(
        self,
        entity: str,
        action: str,
        load: Loader | None,
        entity_uid: Resolver,
        case_ref: Resolver,
        tenant_uid: Resolver,
        reason: Resolver,
        rule_version: Resolver,
        redact_fields: tuple[str, ...],
        ignore_fields: tuple[str, ...],
    ) -> None:
        self.entity = entity
        self.action = action
        self.load = load
        self.entity_uid = entity_uid
        self.case_ref = case_ref
        self.tenant_uid = tenant_uid
        self.reason = reason
        self.rule_version = rule_version
        self.redact_fields = redact_fields
        self.ignore_fields = ignore_fields


def _resolve(spec: Resolver, ctx: AuditContext) -> Any:
    """A resolver is a function of the context, or the name of a handler argument, or of a field of
    the entity (the after-value first, then the before-value)."""
    if spec is None:
        return None
    if callable(spec):
        return spec(ctx)
    if spec in ctx.kwargs:
        return ctx.kwargs[spec]
    for values in (ctx.after, ctx.before):
        if values and values.get(spec) is not None:
            return values[spec]
    return None


def _text(value: Any) -> str | None:
    return None if value is None else str(value)


def _uuid(value: Any) -> uuid.UUID | None:
    """A tenant named by a snapshot field arrives as text; anything that is not an id (a tenant
    code, say) is no tenant here, and must not fail the request after the change is made."""
    if value is None or isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


def _drop(values: dict[str, Any] | None, ignore: tuple[str, ...]) -> dict[str, Any] | None:
    if values is None or not ignore:
        return values
    return {k: v for k, v in values.items() if k not in ignore}


async def _call_loader(load: Loader, kwargs: dict[str, Any], **extra: Any) -> object:
    """Call ``load`` with the handler arguments it names (all, if it takes ``**kwargs``)."""
    params = inspect.signature(load).parameters
    available = {**kwargs, **extra}
    if not any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
        available = {k: v for k, v in available.items() if k in params}
    found = load(**available)
    return await found if inspect.isawaitable(found) else found


def _signature_with_request(fn: Callable[..., Any]) -> inspect.Signature:
    """The handler's signature with its annotations resolved (they may be strings under
    ``from __future__ import annotations``, and the wrapper lives in another module) and one
    extra parameter, so FastAPI hands the wrapper the request."""
    hints = typing.get_type_hints(fn, include_extras=True)
    sig = inspect.signature(fn)
    params = [
        p.replace(annotation=hints.get(p.name, p.annotation)) for p in sig.parameters.values()
    ]
    extra = inspect.Parameter(REQUEST_PARAMETER, inspect.Parameter.KEYWORD_ONLY, annotation=Request)
    var_kw = [p for p in params if p.kind is inspect.Parameter.VAR_KEYWORD]
    params = [p for p in params if p.kind is not inspect.Parameter.VAR_KEYWORD]
    returns = hints.get("return", sig.return_annotation)
    if returns is type(None):
        returns = (
            None  # get_type_hints turns ``-> None`` into NoneType, which FastAPI reads as a body
        )
    return sig.replace(parameters=[*params, extra, *var_kw], return_annotation=returns)


def audited(
    *,
    entity: str,
    action: str,
    load: Loader | None = None,
    entity_uid: Resolver = "uid",
    case_ref: Resolver = None,
    tenant_uid: Resolver = None,
    reason: Resolver = None,
    rule_version: Resolver = None,
    redact_fields: tuple[str, ...] = (),
    ignore_fields: tuple[str, ...] = (),
    capture_before: bool | None = None,
) -> Callable[[Callable[..., Awaitable[Any]]], Callable[..., Awaitable[Any]]]:
    """Audit a route.

    ``entity`` names what changes (``user``, ``task``); ``action`` is one of ``create``,
    ``update``, ``delete``, ``status_change``, ``override``, ``approve``, ``publish``.
    ``load(**route_arguments)`` returns the entity (``None`` when it does not exist); it is also
    given ``result=`` (what the handler returned) for the after-value. Without ``load`` the
    after-value is the handler's result (a model or a mapping): enough for a create, and only a
    create may omit ``load`` (the others raise ValueError when the route is defined).
    The loader must return a fresh read (a session with ``expire_on_commit=False`` hands back the
    object it already holds unless the query uses ``populate_existing``), and should return only
    fields that are not personal data: the store can never be edited afterwards.
    ``capture_before`` defaults to "not for a create".
    ``entity_uid``, ``case_ref``, ``tenant_uid``, ``reason`` and ``rule_version`` are a handler
    argument name, a field of the entity, or a function of ``AuditContext``.
    ``redact_fields`` are stored as ``[redacted]`` at any depth (they still show in
    ``changed_fields``). ``ignore_fields`` (bookkeeping such as ``updated_at``) are left out of the
    record and the comparison, so a call that changes only those records nothing.
    An ``override`` is refused with 422 ``reason_required`` before the handler runs when it has no
    reason or no person behind it.
    """
    if action not in ACTIONS:
        raise ValueError(f"unknown audit action {action!r}")
    if load is None and action != "create":
        raise ValueError(
            f"@audited(action={action!r}) needs load=: without it nothing says what changed"
        )
    before_wanted = action != "create" if capture_before is None else capture_before
    spec = _Spec(
        entity, action, load, entity_uid, case_ref, tenant_uid, reason, rule_version,
        redact_fields, ignore_fields,
    )  # fmt: skip

    def decorate(fn: Callable[..., Awaitable[Any]]) -> Callable[..., Awaitable[Any]]:
        if not inspect.iscoroutinefunction(fn):
            raise TypeError("@audited needs an async route handler")

        @functools.wraps(fn)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            request: Request = kwargs.pop(REQUEST_PARAMETER)
            actor = resolve_actor(request)
            if actor is None:
                # An audited route is always declared for authorization, so a caller is known;
                # without one there is nobody to record, and the change is not made.
                log.error("audit_actor_missing", outcome="failure", entity_type=entity)
                raise HTTPException(503, NOT_MADE)
            before: dict[str, Any] | None = None
            if before_wanted and load is not None:
                try:
                    before = _drop(snapshot(await _call_loader(load, kwargs)), ignore_fields)
                except HTTPException:
                    raise  # the loader refused the call itself (a 404, say): not an audit failure
                except Exception as exc:
                    raise _failed(spec, "before_snapshot", exc, made=False) from None
            if action == "override":
                _require_reason(reason, AuditContext(kwargs, before, None), actor)

            result = await fn(*args, **kwargs)

            try:
                record = await _record_of(spec, request, actor, kwargs, before, result)
            except HTTPException:
                raise
            except Exception as exc:
                raise _failed(spec, "after_snapshot", exc, made=True) from None
            if record is None:
                return result  # nothing changed (a retry, a repeated enable): nothing to record
            try:
                await write_record(getattr(request.app.state, "session_factory", None), record)
            except AuditWriteError:
                raise HTTPException(503, MADE_NOT_RECORDED) from None
            return result

        wrapper.__signature__ = _signature_with_request(fn)  # type: ignore[attr-defined]
        setattr(wrapper, SPEC_ATTRIBUTE, AuditSpec(entity, action))
        return wrapper

    return decorate


def _failed(spec: _Spec, stage: str, exc: Exception, *, made: bool) -> HTTPException:
    """Log what could not be audited and say so. Only the error type is logged, never the message
    or the traceback: they can carry the loader's data or the audited values."""
    log.error(
        "audit_record_failed",
        outcome="failure",
        entity_type=spec.entity,
        action=spec.action,
        stage=stage,
        change_made=made,
        error_type=type(exc).__name__,
    )
    return HTTPException(503, MADE_NOT_RECORDED if made else NOT_MADE)


async def _record_of(
    spec: _Spec,
    request: Request,
    actor: Actor,
    kwargs: dict[str, Any],
    before: dict[str, Any] | None,
    result: object,
) -> AuditRecord | None:
    """The record of what the handler did, or ``None`` when nothing changed."""
    if spec.load is not None:
        found = await _call_loader(spec.load, kwargs, result=result)
        after = _drop(snapshot(found), spec.ignore_fields)
    elif isinstance(result, Response):
        after = None
    else:
        after = _drop(snapshot(result), spec.ignore_fields)
    fields = changed_fields(before, after)
    if not fields:
        return None
    ctx = AuditContext(kwargs, before, after, result)
    route = request.scope.get("route")
    return AuditRecord(
        action=spec.action,
        entity_type=spec.entity,
        actor=actor,
        entity_uid=_text(_resolve(spec.entity_uid, ctx)),
        case_ref=_text(_resolve(spec.case_ref, ctx)),
        tenant_uid=_uuid(_resolve(spec.tenant_uid, ctx)),
        old_values=redact(before, spec.redact_fields),
        new_values=redact(after, spec.redact_fields),
        changed_fields=fields,
        rule_version=_text(_resolve(spec.rule_version, ctx)),
        reason=_text(_resolve(spec.reason, ctx)),
        request_id=getattr(request.state, "request_id", None),
        route=f"{request.method} {route.path}" if route is not None else request.method,
    )


def _require_reason(spec: Resolver, ctx: AuditContext, actor: Actor) -> None:
    reason = _text(_resolve(spec, ctx))
    if actor.user_uid is None or not (reason and reason.strip()):
        raise HTTPException(422, "reason_required")
