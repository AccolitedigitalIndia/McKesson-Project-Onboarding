"""The workflow definition and the catalogues: read from the configurator-service, never from SQL.

The runner reads and writes only its own ``runtime`` schema. The ``config`` schema (the workflow
versions and their steps, the event catalogue, the parameters, the data dictionary, the adapters,
the notification templates, the SLA milestones, the reason codes) belongs to the
configurator-service, and the runner reads it through that service's read API:

* ``GET /workflow-versions/{uid}/snapshot`` is the pinned definition of a version. A *published*
  snapshot never changes, so it is kept for good, by version uid; a draft is never kept;
* ``GET /customer-types/{uid}/current-workflow-version`` is the version a new onboarding starts on:
  a publish moves it, so it is **never** kept;
* everything else (event definitions, parameters, data fields, steps, milestones, adapters,
  templates, SLA milestones, reason codes, document types) changes slowly: it is kept for
  ``CACHE_SECONDS`` and asked again with ``If-None-Match`` (a 304 renews it);
* a batch carries at most ``BATCH`` ids or keys (the service's own limit): a longer one is asked in
  parts.

A configurator-service that cannot be reached, answers 5xx or refuses the runner's key is
``ConfigUnavailable`` (503 ``config_unavailable``): the event is not lost, the sender sends it
again. Nothing is ever answered from a default: a missing definition would be a wrong answer.

Only ids, status codes, the route and the time are logged: never a value.
"""

from __future__ import annotations

import asyncio
import functools
import time
import uuid
from collections import OrderedDict
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol
from urllib.parse import quote

import httpx
from mckesson_logging import correlation_headers, get_logger

from app.errors import TRANSIENT_STATUSES, ApiError

log = get_logger(__name__)

# The most ids or keys one call to the configurator-service carries: a uuid is 37 characters in the
# query string, so 100 are about 3.7 KB (200 came to 7.4 KB, near the 8 KB a server accepts).
BATCH = 100
# how long a slow-changing answer is kept
CACHE_SECONDS = 60.0
# The event definitions and their prerequisite actions are what an administrator switches off to
# stop an intake: they are kept for less, so a switch-off takes effect within this many seconds.
SHORT_SECONDS = 15.0
SHORT_ROUTES = ("/event-definitions", "/restart-rules")
# the most answers kept; the one used longest ago is dropped first
MAX_KEPT = 10_000
# The statuses whose snapshot never changes, so it is kept for good (with a matching hash). The
# snapshot is written only when a version is published; retiring it (a later release) changes the
# status, never the snapshot. A case keeps the version it started on, so cases on a retired version
# go on asking for its snapshot until they end: not keeping it re-read the whole definition on every
# evaluation (QA, 2026-12-24: the runner ran out of memory waking 13 cases on a retired version).
FROZEN_SNAPSHOT_STATUSES = frozenset({"published", "retired"})


class ConfigUnavailable(ApiError):
    """The configurator-service could not answer now (unreachable, 5xx, or it refuses the key)."""

    def __init__(self, reason: str, *, transient: bool = True) -> None:
        super().__init__(
            503, "config_unavailable", f"The configurator service is not available: {reason}"
        )
        # false for a refused key, an unknown status or another 5xx: counted as an attempt
        self.transient = transient


# ---------------------------------------------------------------- what the runner reads
@dataclass(frozen=True)
class PrerequisiteAction:
    position: int
    action_type: str
    params: dict[str, Any]


@dataclass(frozen=True)
class EventDefinition:
    uid: uuid.UUID
    event_type: str
    source_system: str
    statuses: list[str] | None
    description: str | None
    actions: tuple[PrerequisiteAction, ...] = ()
    # what makes two events of this type the same event (config.event_definition.dedupe_rule);
    # None: the sender's dedupe_key is used
    dedupe_rule: dict[str, Any] | None = None


@dataclass(frozen=True)
class CustomerType:
    uid: uuid.UUID
    key: str


@dataclass(frozen=True)
class DataFieldInfo:
    uid: uuid.UUID
    key: str
    label: str
    data_type: str
    is_pii: bool


@dataclass(frozen=True)
class VersionInfo:
    uid: uuid.UUID
    workflow_key: str
    version_no: int
    status: str
    config_scope: str


@dataclass(frozen=True)
class Snapshot:
    version_uid: uuid.UUID
    status: str
    sha256: str
    hash_matches: bool
    snapshot: dict[str, Any]


@dataclass(frozen=True)
class StepInfo:
    uid: uuid.UUID
    code: str
    step_key: str
    name: str
    scope: str


@dataclass(frozen=True)
class MilestoneInfo:
    function_key: str
    function_label: str
    milestone_key: str
    label: str
    fact_key: str


@dataclass(frozen=True)
class SlaMilestoneInfo:
    uid: uuid.UUID
    key: str
    clock_key: str


@dataclass(frozen=True)
class OperationPolicy:
    """What the catalog says about an adapter operation: may it be repeated, and how long may it
    take. An operation with no row is not repeatable and has no timeout of its own."""

    idempotent: bool = False
    timeout_seconds: float | None = None


@dataclass(frozen=True)
class CaseViewField:
    key: str
    label: str
    data_type: str
    showable: bool


@dataclass(frozen=True)
class CaseViewTemplate:
    """The published template of a department case view (``config.case_view_template``)."""

    code: str
    version_no: int
    name: str
    department: str | None
    header_fields: list[str]
    fields: list[CaseViewField]


@dataclass(frozen=True)
class TaskTypeInfo:
    """A task type (``config.task_type``): how long a department task may wait for an assignee."""

    code: str
    name: str
    department: str
    match_title: str | None
    assign_within_minutes: int
    repeat_every_minutes: int
    business_hours_only: bool
    enabled: bool


class ConfigCatalog(Protocol):
    """Everything the runner knows of the workflow definition and the catalogues."""

    async def event_definition(self, event_type: str) -> EventDefinition | None: ...

    async def event_definition_by_uid(self, uid: uuid.UUID) -> EventDefinition | None: ...

    async def event_definitions(self) -> list[EventDefinition]:
        """Every event type, with its prerequisite actions, in the order of the event type."""
        ...

    async def restart_rules(self) -> list[tuple[str, list[str]]]:
        """(restart event type, the event patterns it makes the step forget)."""
        ...

    async def customer_type_uid(self, key: str) -> uuid.UUID | None: ...

    async def customer_types(self, uids: Iterable[uuid.UUID]) -> dict[uuid.UUID, CustomerType]: ...

    async def customer_type_keys(self) -> list[str]: ...

    async def current_version_uid(
        self, customer_type_uid: uuid.UUID, *, for_child: bool = False
    ) -> uuid.UUID | None: ...

    async def data_fields_by_key(self, keys: Sequence[str]) -> dict[str, DataFieldInfo]: ...

    async def data_fields_by_uid(
        self, uids: Iterable[uuid.UUID]
    ) -> dict[uuid.UUID, DataFieldInfo]: ...

    async def reason_code_uid(self, scope: str, code_key: str) -> uuid.UUID | None: ...

    async def versions(self, uids: Iterable[uuid.UUID]) -> dict[uuid.UUID, VersionInfo]: ...

    async def snapshot(self, version_uid: uuid.UUID) -> Snapshot | None: ...

    async def steps_of_version(self, version_uid: uuid.UUID) -> list[StepInfo]: ...

    async def steps(self, uids: Iterable[uuid.UUID]) -> dict[uuid.UUID, StepInfo]: ...

    async def milestones_of_version(self, version_uid: uuid.UUID) -> list[MilestoneInfo]: ...

    async def parameter(self, key: str, version_uid: uuid.UUID | None) -> str | None: ...

    async def document_type_uid(self, key: str) -> uuid.UUID | None: ...

    async def document_type_names(self, keys: Sequence[str]) -> dict[str, str]: ...

    async def sla_milestones_by_key(self, key: str) -> SlaMilestoneInfo | None: ...

    async def sla_milestones_by_uid(
        self, uids: Iterable[uuid.UUID]
    ) -> dict[uuid.UUID, SlaMilestoneInfo]: ...

    async def adapter_operation_uid(
        self, adapter_key: str, operation_key: str
    ) -> uuid.UUID | None: ...

    async def adapter_operation_policy(self, operation_key: str) -> OperationPolicy: ...

    async def task_types(self) -> list[TaskTypeInfo]: ...

    async def case_view_templates(self, roles: Sequence[str]) -> list[CaseViewTemplate]:
        """The published template of each role that has one, each once (by role)."""
        ...

    async def task_type_code(self, role: str, title: str) -> str | None:
        """The type a new internal task of this role and title gets, or None."""
        ...

    async def calendar(self, key: str) -> dict[str, Any] | None:
        """A business calendar (working periods and holidays) as the snapshot shapes it."""
        ...

    async def notification_template_uid(self, key: str) -> uuid.UUID | None: ...

    async def notification_audience_uid(self, key: str) -> uuid.UUID | None: ...


# ---------------------------------------------------------------- parsing the answers
def _uuid(value: Any) -> uuid.UUID:
    return uuid.UUID(str(value))


def _event_definition(raw: dict[str, Any]) -> EventDefinition:
    statuses = raw.get("statuses")
    return EventDefinition(
        uid=_uuid(raw["uid"]),
        event_type=raw["event_type"],
        source_system=raw["source_system"],
        statuses=list(statuses) if statuses else None,
        description=raw.get("description"),
        dedupe_rule=raw.get("dedupe_rule") if isinstance(raw.get("dedupe_rule"), dict) else None,
        actions=tuple(
            PrerequisiteAction(
                int(a["position"]),
                a["action_type"],
                a["params"] if isinstance(a["params"], dict) else {},
            )
            for a in raw.get("prerequisite_actions") or []
        ),
    )


def _data_field(raw: dict[str, Any]) -> DataFieldInfo:
    return DataFieldInfo(
        _uuid(raw["uid"]), raw["field_key"], raw["label"], raw["data_type"], bool(raw["is_pii"])
    )


def _step(raw: dict[str, Any]) -> StepInfo:
    return StepInfo(_uuid(raw["uid"]), raw["code"], raw["step_key"], raw["name"], raw["scope"])


def _chunks(items: Sequence[Any]) -> list[Sequence[Any]]:
    return [items[i : i + BATCH] for i in range(0, len(items), BATCH)]


# ---------------------------------------------------------------- the HTTP client
@dataclass
class _Kept:
    body: Any  # None: the service said "no such thing" (a short-lived negative answer)
    etag: str | None
    expires: float | None  # None: kept for good (an immutable answer)


@dataclass
class ConfiguratorServiceClient:
    """The HTTP client of the configurator-service, with the caches described above.

    The cache is one entry for each thing asked (a route with its parameters, or ONE uid or key of
    a batch: only the ones that are not kept are asked), bounded to ``max_kept`` entries (the one
    used longest ago goes first) and swept of entries that expired long ago. Two callers that ask
    the same thing while it is on its way share the one answer (so a start-up burst makes one call,
    not one for each event)."""

    http: httpx.AsyncClient
    clock: Callable[[], float] = time.monotonic
    cache_seconds: float = CACHE_SECONDS
    max_kept: int = MAX_KEPT
    _kept: OrderedDict[str, _Kept] = field(default_factory=OrderedDict)
    _inflight: dict[str, asyncio.Future[Any]] = field(default_factory=dict)
    _next_sweep: float = 0.0

    @classmethod
    def from_config(
        cls,
        *,
        base_url: str,
        service_token: str,
        timeout_seconds: float = 5.0,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> ConfiguratorServiceClient:
        # The service answers only a caller that holds a key (X-Service-Token), and the key says
        # who is calling: this one opens only the read API of the runner.
        return cls(
            httpx.AsyncClient(
                base_url=base_url,
                timeout=timeout_seconds,
                transport=transport,
                headers={"x-service-token": service_token},
            ),
            clock=clock,
        )

    async def aclose(self) -> None:
        await self.http.aclose()

    # ---- the cache
    def _ttl(self, path: str) -> float:
        """How long an answer of this route is kept. The event definitions and their prerequisite
        actions are what an administrator switches off to stop an intake, so they are kept for a
        shorter time than the rest (``SHORT_SECONDS``)."""
        if path.startswith(SHORT_ROUTES):
            return min(self.cache_seconds, SHORT_SECONDS)
        return self.cache_seconds

    def _recall(self, key: str) -> _Kept | None:
        kept = self._kept.get(key)
        if kept is not None:
            self._kept.move_to_end(key)
        return kept

    def _fresh(self, kept: _Kept) -> bool:
        return kept.expires is None or self.clock() < kept.expires

    def _remember(self, key: str, body: Any, etag: str | None, ttl: float | None) -> None:
        now = self.clock()
        self._kept[key] = _Kept(body, etag, None if ttl is None else now + ttl)
        self._kept.move_to_end(key)
        if now >= self._next_sweep:
            # an entry that expired more than a period ago is not going to be revalidated any more
            gone = [
                k
                for k, v in self._kept.items()
                if v.expires is not None and v.expires + self.cache_seconds < now
            ]
            for k in gone:
                del self._kept[k]
            self._next_sweep = now + self.cache_seconds
        while len(self._kept) > self.max_kept:
            self._kept.popitem(last=False)  # the one used longest ago

    async def _once(self, key: str, make: Callable[[], Awaitable[Any]]) -> Any:
        """One call for all that ask the same thing at the same time."""
        running = self._inflight.get(key)
        if running is None:
            running = asyncio.ensure_future(make())
            self._inflight[key] = running
            running.add_done_callback(functools.partial(self._landed, key))
        return await asyncio.shield(running)

    def _landed(self, key: str, done: asyncio.Future[Any]) -> None:
        if self._inflight.get(key) is done:
            del self._inflight[key]
        if not done.cancelled():
            done.exception()  # read, so an error nobody awaits any more is not reported twice

    # ---- the one place that calls
    async def _call(
        self, path: str, params: dict[str, str] | None, headers: dict[str, str]
    ) -> httpx.Response:
        started = time.perf_counter()
        try:
            response = await self.http.get(path, params=params, headers=headers)
        except httpx.HTTPError as exc:
            log.warning(
                "configurator_call_failed",
                path=_route(path),
                error=type(exc).__name__,  # the class only: httpx messages can carry the URL
                duration_ms=round((time.perf_counter() - started) * 1000, 1),
            )
            raise ConfigUnavailable(f"unreachable ({type(exc).__name__})") from exc
        log.info(
            "configurator_call_completed",
            path=_route(path),
            status_code=response.status_code,
            duration_ms=round((time.perf_counter() - started) * 1000, 1),
        )
        if response.status_code not in (200, 304, 404):
            log.error(
                "configurator_call_refused", path=_route(path), status_code=response.status_code
            )
            raise ConfigUnavailable(
                f"HTTP {response.status_code}",
                transient=response.status_code in TRANSIENT_STATUSES,
            )
        return response

    async def _get(
        self, path: str, params: dict[str, str] | None = None, *, keep: bool = True
    ) -> Any | None:
        """The JSON answer of a GET, or None for a 404 (kept for a short time too: a parameter
        that does not exist is asked again and again). ``keep=False``: never kept and never shared
        (an answer a publish can move). A published snapshot is kept for good by ``snapshot``."""
        if not keep:
            return await self._load(path, params, None, None)
        key = path + "?" + "&".join(f"{k}={v}" for k, v in sorted((params or {}).items()))
        kept = self._recall(key)
        if kept is not None and self._fresh(kept):
            return kept.body
        return await self._once(key, lambda: self._load(path, params, key, kept))

    async def _load(
        self, path: str, params: dict[str, str] | None, key: str | None, kept: _Kept | None
    ) -> Any | None:
        headers = {**correlation_headers()}
        if kept is not None and kept.etag and kept.body is not None:
            headers["if-none-match"] = kept.etag
        response = await self._call(path, params, headers)
        if response.status_code == 304 and kept is not None:
            kept.expires = self.clock() + self._ttl(path)
            return kept.body
        if response.status_code == 404:
            if key is not None:
                self._remember(key, None, None, self._ttl(path))
            return None
        body = response.json()
        if key is not None:
            self._remember(key, body, response.headers.get("etag"), self._ttl(path))
        return body

    async def _batch(
        self, path: str, name: str, items: Sequence[str], ident: str = "uid"
    ) -> list[dict[str, Any]]:
        """The rows for these uids or keys (``ident`` is the field that names a row). Each is kept
        on its own, so only the ones not kept are asked, in parts of at most ``BATCH``. An item the
        service has no row for is kept as absent for a short time."""
        found: list[dict[str, Any]] = []
        missing: list[str] = []
        for item in sorted(set(items)):
            kept = self._recall(f"{path}|{name}|{item}")
            if kept is not None and self._fresh(kept):
                if kept.body is not None:
                    found.append(kept.body)
            else:
                missing.append(item)
        for part in _chunks(missing):
            rows = await self._once(
                f"{path}?{name}={','.join(part)}",
                functools.partial(self._load_rows, path, name, part),
            )
            by_ident = {str(r[ident]): r for r in rows}
            ttl = self._ttl(path)
            for item in part:
                row = by_ident.get(item)
                self._remember(f"{path}|{name}|{item}", row, None, ttl)
                if row is not None:
                    found.append(row)
        return found

    async def _load_rows(self, path: str, name: str, part: Sequence[str]) -> list[dict[str, Any]]:
        response = await self._call(path, {name: ",".join(part)}, {**correlation_headers()})
        if response.status_code == 404:
            return []
        rows: list[dict[str, Any]] = response.json() or []
        return rows

    # ---- events
    async def event_definition(self, event_type: str) -> EventDefinition | None:
        body = await self._get(f"/event-definitions/{event_type}")
        return _event_definition(body) if body else None

    async def event_definition_by_uid(self, uid: uuid.UUID) -> EventDefinition | None:
        rows = await self._batch("/event-definitions", "uids", [str(uid)])
        return _event_definition(rows[0]) if rows else None

    async def event_definitions(self) -> list[EventDefinition]:
        return [_event_definition(r) for r in await self._get("/event-definitions") or []]

    async def restart_rules(self) -> list[tuple[str, list[str]]]:
        rows = await self._get("/restart-rules") or []
        return [
            (r["event_type"], list((r["params"] or {}).get("forget_events") or [])) for r in rows
        ]

    # ---- customer types and versions
    async def customer_type_uid(self, key: str) -> uuid.UUID | None:
        rows = await self._batch("/customer-types", "keys", [key], "key")
        return _uuid(rows[0]["uid"]) if rows else None

    async def customer_types(self, uids: Iterable[uuid.UUID]) -> dict[uuid.UUID, CustomerType]:
        rows = await self._batch("/customer-types", "uids", [str(u) for u in uids])
        return {_uuid(r["uid"]): CustomerType(_uuid(r["uid"]), r["key"]) for r in rows}

    async def customer_type_keys(self) -> list[str]:
        return [r["key"] for r in await self._get("/customer-types") or []]

    async def current_version_uid(
        self, customer_type_uid: uuid.UUID, *, for_child: bool = False
    ) -> uuid.UUID | None:
        # never kept: a publish moves it
        body = await self._get(
            f"/customer-types/{customer_type_uid}/current-workflow-version",
            {"for_child": "true" if for_child else "false"},
            keep=False,
        )
        return _uuid(body["workflow_version_uid"]) if body else None

    async def versions(self, uids: Iterable[uuid.UUID]) -> dict[uuid.UUID, VersionInfo]:
        rows = await self._batch("/workflow-versions", "uids", [str(u) for u in uids])
        return {
            _uuid(r["uid"]): VersionInfo(
                _uuid(r["uid"]), r["workflow_key"], r["version_no"], r["status"], r["config_scope"]
            )
            for r in rows
        }

    async def snapshot(self, version_uid: uuid.UUID) -> Snapshot | None:
        path = f"/workflow-versions/{version_uid}/snapshot"
        key = path + "?"
        kept = self._recall(key)
        if kept is not None and kept.expires is None:
            body = kept.body  # a published or retired snapshot never changes
        else:
            # never kept unless frozen and intact; concurrent first asks share one call
            body = await self._once(key, lambda: self._load_snapshot(path, key))
            if body is None:
                return None
        return Snapshot(
            _uuid(body["version_uid"]),
            body["status"],
            body["sha256"],
            bool(body["hash_matches"]),
            body["snapshot"],
        )

    async def _load_snapshot(self, path: str, key: str) -> Any | None:
        body = await self._load(path, None, None, None)
        if body is not None and body["status"] in FROZEN_SNAPSHOT_STATUSES and body["hash_matches"]:
            self._remember(key, body, body["sha256"], None)
        return body

    async def steps_of_version(self, version_uid: uuid.UUID) -> list[StepInfo]:
        rows = await self._get(f"/workflow-versions/{version_uid}/steps") or []
        return [_step(r) for r in rows]

    async def steps(self, uids: Iterable[uuid.UUID]) -> dict[uuid.UUID, StepInfo]:
        rows = await self._batch("/workflow-steps", "uids", [str(u) for u in uids])
        return {_uuid(r["uid"]): _step(r) for r in rows}

    async def milestones_of_version(self, version_uid: uuid.UUID) -> list[MilestoneInfo]:
        rows = await self._get(f"/workflow-versions/{version_uid}/milestones") or []
        return [
            MilestoneInfo(
                r["function_key"],
                r["function_label"],
                r["milestone_key"],
                r["label"],
                r["fact_key"],
            )
            for r in rows
        ]

    # ---- parameters and reference data
    async def parameter(self, key: str, version_uid: uuid.UUID | None) -> str | None:
        params = {"workflow_version_uid": str(version_uid)} if version_uid else None
        body = await self._get(f"/parameters/{key}", params)
        return body["value_text"] if body else None

    async def data_fields_by_key(self, keys: Sequence[str]) -> dict[str, DataFieldInfo]:
        rows = await self._batch("/data-fields", "keys", list(keys), "field_key")
        return {r["field_key"]: _data_field(r) for r in rows}

    async def data_fields_by_uid(self, uids: Iterable[uuid.UUID]) -> dict[uuid.UUID, DataFieldInfo]:
        rows = await self._batch("/data-fields", "uids", [str(u) for u in uids])
        return {_uuid(r["uid"]): _data_field(r) for r in rows}

    async def reason_code_uid(self, scope: str, code_key: str) -> uuid.UUID | None:
        rows = await self._get("/reason-codes", {"scope": scope, "code_key": code_key}) or []
        return _uuid(rows[0]["uid"]) if rows else None

    async def document_type_uid(self, key: str) -> uuid.UUID | None:
        rows = await self._batch("/document-types", "keys", [key], "type_key")
        return _uuid(rows[0]["uid"]) if rows else None

    async def document_type_names(self, keys: Sequence[str]) -> dict[str, str]:
        rows = await self._batch("/document-types", "keys", list(keys), "type_key")
        return {r["type_key"]: r["name"] for r in rows}

    async def sla_milestones_by_key(self, key: str) -> SlaMilestoneInfo | None:
        rows = await self._batch("/sla-milestones", "keys", [key], "milestone_key")
        return (
            SlaMilestoneInfo(_uuid(rows[0]["uid"]), rows[0]["milestone_key"], rows[0]["clock_key"])
            if rows
            else None
        )

    async def sla_milestones_by_uid(
        self, uids: Iterable[uuid.UUID]
    ) -> dict[uuid.UUID, SlaMilestoneInfo]:
        rows = await self._batch("/sla-milestones", "uids", [str(u) for u in uids])
        return {
            _uuid(r["uid"]): SlaMilestoneInfo(_uuid(r["uid"]), r["milestone_key"], r["clock_key"])
            for r in rows
        }

    async def adapter_operation_uid(self, adapter_key: str, operation_key: str) -> uuid.UUID | None:
        rows = (
            await self._get(
                "/adapter-operations", {"adapter_key": adapter_key, "operation_key": operation_key}
            )
            or []
        )
        return _uuid(rows[0]["uid"]) if rows else None

    async def adapter_operation_policy(self, operation_key: str) -> OperationPolicy:
        adapter, _, operation = operation_key.partition(".")
        rows = (
            await self._get(
                "/adapter-operations", {"adapter_key": adapter, "operation_key": operation}
            )
            or []
        )
        if not rows:
            return OperationPolicy()
        seconds = rows[0].get("default_timeout_seconds")
        return OperationPolicy(
            idempotent=bool(rows[0]["idempotent"]),
            timeout_seconds=float(seconds) if seconds is not None and float(seconds) > 0 else None,
        )

    async def task_types(self) -> list[TaskTypeInfo]:
        rows = await self._get("/task-types") or []
        return [
            TaskTypeInfo(
                str(r["code"]),
                str(r["name"]),
                str(r["department"]),
                r.get("match_title"),
                int(r["assign_within_minutes"]),
                int(r["repeat_every_minutes"]),
                bool(r["business_hours_only"]),
                bool(r["enabled"]),
            )
            for r in rows
        ]

    async def case_view_templates(self, roles: Sequence[str]) -> list[CaseViewTemplate]:
        if not roles:
            return []
        rows = (
            await self._get("/case-view-templates", {"roles": ",".join(sorted(set(roles)))}) or []
        )
        return [
            CaseViewTemplate(
                str(r["code"]),
                int(r["version_no"]),
                str(r["name"]),
                r.get("department"),
                [str(h) for h in r["header_fields"]],
                [
                    CaseViewField(
                        str(f["key"]), str(f["label"]), str(f["data_type"]), bool(f["showable"])
                    )
                    for f in r["fields"]
                ],
            )
            for r in rows
        ]

    async def task_type_code(self, role: str, title: str) -> str | None:
        found = await self._get("/task-types/resolve", {"role": role, "title": title}, keep=False)
        return None if not found or found.get("code") is None else str(found["code"])

    async def calendar(self, key: str) -> dict[str, Any] | None:
        found = await self._get(f"/calendars/{quote(key, safe='')}")
        return found if isinstance(found, dict) else None

    async def notification_template_uid(self, key: str) -> uuid.UUID | None:
        rows = await self._batch("/notification-templates", "keys", [key], "template_key")
        return _uuid(rows[0]["uid"]) if rows else None

    async def notification_audience_uid(self, key: str) -> uuid.UUID | None:
        rows = await self._batch("/notification-audiences", "keys", [key], "audience_key")
        return _uuid(rows[0]["uid"]) if rows else None


def _route(path: str) -> str:
    """The route without the ids in it (``/workflow-versions/<uid>/steps``), for the log."""
    return "/".join("{uid}" if _is_uuid(p) else p for p in path.split("/"))


def _is_uuid(value: str) -> bool:
    try:
        uuid.UUID(value)
    except ValueError:
        return False
    return True


# ---------------------------------------------------------------- the catalog the runner uses
_catalog: ConfigCatalog | None = None


def use(catalog: ConfigCatalog | None) -> None:
    """Set the catalog every repository uses (None: none)."""
    global _catalog
    _catalog = catalog


def current() -> ConfigCatalog:
    if _catalog is None:
        raise ConfigUnavailable("the runner has no CONFIGURATOR_SERVICE_URL")
    return _catalog
