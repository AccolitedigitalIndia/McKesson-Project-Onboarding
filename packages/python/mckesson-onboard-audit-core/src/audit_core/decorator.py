"""``@audited``: record what a route changed, who changed it and when, by decorating the route.

    @router.patch("/{uid}", response_model=UserOut)
    @trusted_service_for(BFF_INTERNAL)
    @audited(entity="user", action="update", load=load_user, session=get_session)
    async def update_user(uid: UUID, body: UserUpdate, service: Service) -> object: ...

The decorator runs ``load`` (an async or plain function that gets the route's own arguments by
name, and returns the entity as a mapping or a model, or ``None``) before and after the handler,
compares the two snapshots, and writes one row to ``audit.audit_log`` when the handler succeeded
and something changed. Nothing is written when the handler raises.

``session`` is the route's own session dependency (the one its repository uses): FastAPI hands the
decorator the same session for the request, so the audit row is written on it, after the handler
has committed, and the request needs ONE database connection (a second one, taken while the first
is held, would exhaust the pool under load). Without ``session`` the row is written through
``app.state.session_factory`` in a connection of its own.

If the row cannot be made or stored, the client gets a 503 ``audit_unavailable`` whose
``change_made`` is true, and ``audit_record_failed`` is logged at ERROR with the entity: a retry of
the request does not write the missing row (the change is already there, and the retry is usually
refused as a repeat), so that log line is the only trace. Not built: writing the row in the
handler's own transaction, which would close this gap.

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

from fastapi import Depends, HTTPException, Request
from mckesson_logging import get_logger
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.responses import JSONResponse

from audit_core.actor import resolve_actor
from audit_core.diff import changed_fields, redact, snapshot
from audit_core.store import AuditWriteError, write_record
from audit_core.types import ACTIONS, Actor, AuditContext, AuditRecord

log = get_logger(__name__)

SPEC_ATTRIBUTE = "__audit_spec__"
REQUEST_PARAMETER = "audit_request__"
SESSION_PARAMETER = "audit_session__"

# What the client is told. The first one means the change was NOT made; the second that it WAS.
NOT_MADE = "The change was not made: it could not be audited"
MADE_NOT_RECORDED = "The change was made but its audit record could not be stored"

Resolver = str | Callable[[AuditContext], Any] | None
Loader = Callable[..., Any]


def _refuse(status: int, code: str, message: str, *, change_made: bool = False) -> JSONResponse:
    """An answer in the shape the services use for their own refusals (``code`` and ``message``)."""
    return JSONResponse(
        status_code=status,
        content={"code": code, "message": message, "change_made": change_made},
    )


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
        load: Loader,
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


def _request_parameters(fn: Callable[..., Any]) -> list[str]:
    """Names of the handler's own parameters typed ``Request`` (usually ``request``)."""
    hints = typing.get_type_hints(fn, include_extras=True)
    return [name for name in inspect.signature(fn).parameters if hints.get(name) is Request]


def _signature_with_extras(
    fn: Callable[..., Any], session: Callable[..., Any] | None
) -> inspect.Signature:
    """The handler's signature with its annotations resolved (they may be strings under
    ``from __future__ import annotations``, and the wrapper lives in another module) and the
    parameters the decorator needs: the request, and the route's session dependency."""
    hints = typing.get_type_hints(fn, include_extras=True)
    sig = inspect.signature(fn)
    # FastAPI injects one ``Request`` per route (the last parameter of that type wins), so the
    # handler's own ``request`` is left out here and handed over by the wrapper instead.
    own_requests = _request_parameters(fn)
    params = [
        p.replace(annotation=hints.get(p.name, p.annotation))
        for p in sig.parameters.values()
        if p.name not in own_requests
    ]
    extras = [
        inspect.Parameter(REQUEST_PARAMETER, inspect.Parameter.KEYWORD_ONLY, annotation=Request)
    ]
    if session is not None:
        extras.append(
            inspect.Parameter(
                SESSION_PARAMETER,
                inspect.Parameter.KEYWORD_ONLY,
                annotation=AsyncSession,
                default=Depends(session),
            )
        )
    var_kw = [p for p in params if p.kind is inspect.Parameter.VAR_KEYWORD]
    params = [p for p in params if p.kind is not inspect.Parameter.VAR_KEYWORD]
    returns = hints.get("return", sig.return_annotation)
    if returns is type(None):
        returns = (
            None  # get_type_hints turns ``-> None`` into NoneType, which FastAPI reads as a body
        )
    return sig.replace(parameters=[*params, *extras, *var_kw], return_annotation=returns)


def audited(
    *,
    entity: str,
    action: str,
    load: Loader,
    session: Callable[..., Any] | None = None,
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
    given ``result=`` (what the handler returned) for the after-value. ``load`` is required, for a
    create too: it is where the record is cut down to fields that are not personal data, because
    the store can never be edited afterwards (a whole API model would store every field of it). It
    must return a fresh read: a session with ``expire_on_commit=False`` hands back the object it
    already holds unless the query uses ``populate_existing``.
    ``session`` is the route's session dependency (see the module docstring).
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
    if load is None:
        raise ValueError("@audited needs load=: it says which fields the record keeps")
    before_wanted = action != "create" if capture_before is None else capture_before
    spec = _Spec(
        entity, action, load, entity_uid, case_ref, tenant_uid, reason, rule_version,
        redact_fields, ignore_fields,
    )  # fmt: skip

    def decorate(fn: Callable[..., Awaitable[Any]]) -> Callable[..., Awaitable[Any]]:
        if not inspect.iscoroutinefunction(fn):
            raise TypeError("@audited needs an async route handler")

        own_requests = _request_parameters(fn)

        @functools.wraps(fn)
        async def wrapper(*args: Any, **kwargs: Any) -> Any:
            request: Request = kwargs.pop(REQUEST_PARAMETER)
            own_session: AsyncSession | None = kwargs.pop(SESSION_PARAMETER, None)
            actor = resolve_actor(request)
            if actor is None:
                # An audited route is always declared for authorization, so a caller is known;
                # without one there is nobody to record, and the change is not made.
                log.error("audit_actor_missing", outcome="failure", entity_type=entity)
                return _refuse(503, "audit_unavailable", NOT_MADE)
            before: dict[str, Any] | None = None
            if before_wanted:
                try:
                    before = _drop(snapshot(await _call_loader(load, kwargs)), ignore_fields)
                except HTTPException:
                    raise  # the loader refused the call itself (a 404, say): not an audit failure
                except Exception as exc:
                    return _failed(spec, "before_snapshot", exc, made=False)
            if action == "override":
                _require_reason(reason, AuditContext(kwargs, before, None), actor)

            result = await fn(*args, **kwargs, **dict.fromkeys(own_requests, request))

            try:
                record = await _record_of(spec, request, actor, kwargs, before, result)
            except HTTPException:
                raise
            except Exception as exc:
                return _failed(spec, "after_snapshot", exc, made=True)
            if record is None:
                return result  # nothing changed (a retry, a repeated enable): nothing to record
            target = own_session or getattr(request.app.state, "session_factory", None)
            try:
                await write_record(target, record)
            except AuditWriteError:
                return _refuse(503, "audit_unavailable", MADE_NOT_RECORDED, change_made=True)
            return result

        wrapper.__signature__ = _signature_with_extras(fn, session)  # type: ignore[attr-defined]
        setattr(wrapper, SPEC_ATTRIBUTE, AuditSpec(entity, action))
        return wrapper

    return decorate


def _failed(spec: _Spec, stage: str, exc: Exception, *, made: bool) -> JSONResponse:
    """Log what could not be audited and answer 503. Only the error type is logged, never the
    message or the traceback: they can carry the loader's data or the audited values."""
    log.error(
        "audit_record_failed",
        outcome="failure",
        entity_type=spec.entity,
        action=spec.action,
        stage=stage,
        change_made=made,
        error_type=type(exc).__name__,
    )
    return _refuse(
        503, "audit_unavailable", MADE_NOT_RECORDED if made else NOT_MADE, change_made=made
    )


async def _record_of(
    spec: _Spec,
    request: Request,
    actor: Actor,
    kwargs: dict[str, Any],
    before: dict[str, Any] | None,
    result: object,
) -> AuditRecord | None:
    """The record of what the handler did, or ``None`` when nothing changed."""
    found = await _call_loader(spec.load, kwargs, result=result)
    after = _drop(snapshot(found), spec.ignore_fields)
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
