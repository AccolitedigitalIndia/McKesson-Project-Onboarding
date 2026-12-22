from __future__ import annotations

import pytest
from fastapi import Request
from structlog.testing import capture_logs

from audit_core import AuditRecord, AuditWriteError
from audit_core import decorator as decorator_module
from testing.helpers import ACTOR, THING, Caller, Store, build_app, client


# Module level, like a real route's: the decorator resolves a handler's annotations with
# ``typing.get_type_hints``, which cannot see names local to a function.
async def _fake_session() -> object:
    return object()


@pytest.fixture
def written(monkeypatch: pytest.MonkeyPatch) -> list[AuditRecord]:
    records: list[AuditRecord] = []

    async def fake_write(factory: object, record: AuditRecord) -> None:
        records.append(record)

    monkeypatch.setattr(decorator_module, "write_record", fake_write)
    return records


async def test_an_update_records_old_and_new_value_who_and_what_changed(
    written: list[AuditRecord],
) -> None:
    store = Store()
    async with client(build_app(store, Caller())) as c:
        response = await c.patch(f"/things/{THING}", json={"name": "b"})
    assert response.status_code == 200
    (record,) = written
    assert record.action == "update"
    assert record.entity_type == "thing"
    assert record.entity_uid == str(THING)
    assert record.changed_fields == ["name"]
    assert record.actor.user_uid == ACTOR
    # the name is redacted on both sides, the credential-like key never shows a value
    assert record.old_values is not None and record.new_values is not None
    assert record.old_values["name"] == record.new_values["name"] == "[redacted]"
    assert record.old_values["password_hash"] == "[redacted]"
    assert record.route == "PATCH /things/{uid}"


async def test_a_status_change_with_no_response_body_is_recorded(
    written: list[AuditRecord],
) -> None:
    async with client(build_app(Store(), Caller())) as c:
        response = await c.post(f"/things/{THING}/disable")
    assert response.status_code == 204
    (record,) = written
    assert record.action == "status_change"
    assert record.changed_fields == ["status"]
    assert record.old_values is not None and record.old_values["status"] == "active"
    assert record.new_values is not None and record.new_values["status"] == "disabled"


async def test_a_create_has_no_old_value_and_records_who_created_it(
    written: list[AuditRecord],
) -> None:
    async with client(build_app(Store(), Caller())) as c:
        response = await c.post("/things", json={"name": "n"})
    assert response.status_code == 200
    (record,) = written
    assert record.action == "create"
    assert record.old_values is None
    assert record.new_values is not None and record.new_values["status"] == "active"
    assert record.entity_uid == record.new_values["uid"]
    assert record.actor.user_uid == ACTOR


async def test_nothing_is_recorded_when_nothing_changed(written: list[AuditRecord]) -> None:
    async with client(build_app(Store(), Caller())) as c:
        await c.patch(f"/things/{THING}", json={})
    assert written == []


async def test_nothing_is_recorded_when_the_handler_fails(written: list[AuditRecord]) -> None:
    async with client(build_app(Store(), Caller())) as c:
        with pytest.raises(RuntimeError):
            await c.patch(f"/things/{THING}", json={"name": "boom"})
    assert written == []


async def test_a_trusted_service_is_recorded_with_the_person_it_acts_for(
    written: list[AuditRecord],
) -> None:
    caller = Caller(None, trusted_service=True, service_name="bff-internal")
    async with client(build_app(Store(), caller)) as c:
        await c.post(f"/things/{THING}/disable", headers={"X-Actor-Uid": str(ACTOR)})
    (record,) = written
    assert record.actor.service == "bff-internal"
    assert record.actor.user_uid == ACTOR


async def test_a_call_with_no_known_actor_still_runs_and_records_nothing(
    written: list[AuditRecord],
) -> None:
    store = Store()
    with capture_logs() as logs:
        async with client(build_app(store, None)) as c:
            response = await c.post(f"/things/{THING}/disable")
    assert response.status_code == 204
    assert store.rows[THING]["status"] == "disabled"  # the audit never blocks the change
    assert written == []
    [lost] = [e for e in logs if e["event"] == "audit_record_failed"]
    assert lost["stage"] == "actor" and lost["entity_type"] == "thing"


async def test_an_override_without_a_reason_is_refused_and_the_handler_does_not_run(
    written: list[AuditRecord],
) -> None:
    store = Store()
    async with client(build_app(store, Caller())) as c:
        for body in ({}, {"reason": "   "}):
            response = await c.post(f"/things/{THING}/override", json=body)
            assert response.status_code == 422
    assert store.rows[THING]["status"] == "active"
    assert written == []


async def test_an_override_with_a_service_but_no_person_is_refused(
    written: list[AuditRecord],
) -> None:
    caller = Caller(None, trusted_service=True, service_name="bff-internal")
    async with client(build_app(Store(), caller)) as c:
        response = await c.post(f"/things/{THING}/override", json={"reason": "manual check"})
    assert response.status_code == 422
    assert written == []


async def test_an_override_with_a_reason_and_a_person_is_recorded(
    written: list[AuditRecord],
) -> None:
    async with client(build_app(Store(), Caller())) as c:
        response = await c.post(f"/things/{THING}/override", json={"reason": "manual check done"})
    assert response.status_code == 200
    (record,) = written
    assert record.action == "override"
    assert record.reason == "manual check done"
    assert record.actor.user_uid == ACTOR


async def test_a_record_that_cannot_be_stored_does_not_fail_the_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def failing_write(factory: object, record: AuditRecord) -> None:
        raise AuditWriteError

    monkeypatch.setattr(decorator_module, "write_record", failing_write)
    store = Store()
    async with client(build_app(store, Caller())) as c:
        response = await c.post(f"/things/{THING}/disable")
    assert response.status_code == 204
    assert store.rows[THING]["status"] == "disabled"


async def test_a_store_that_fails_in_an_unexpected_way_does_not_fail_the_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def odd_write(factory: object, record: AuditRecord) -> None:
        raise TypeError("a value the store cannot take: secret detail")

    monkeypatch.setattr(decorator_module, "write_record", odd_write)
    with capture_logs() as logs:
        async with client(build_app(Store(), Caller())) as c:
            response = await c.post(f"/things/{THING}/disable")
    assert response.status_code == 204
    [lost] = [e for e in logs if e["event"] == "audit_record_failed"]
    assert lost["stage"] == "write" and lost["error_type"] == "TypeError"
    assert "secret detail" not in repr(logs)  # the type is logged, never the message


def test_an_unknown_action_is_refused_when_the_route_is_defined() -> None:
    with pytest.raises(ValueError):
        decorator_module.audited(entity="x", action="rename", load=lambda: None)


async def test_bookkeeping_fields_are_left_out_and_a_change_of_only_those_records_nothing(
    written: list[AuditRecord],
) -> None:
    from fastapi import FastAPI

    from audit_core import audited

    rows = {"status": "active", "updated_at": 1}
    app = FastAPI()
    app.state.session_factory = object()

    async def load() -> dict[str, object]:
        return dict(rows)

    @app.post("/touch")
    @audited(
        entity="thing", action="update", load=load, ignore_fields=("updated_at",), entity_uid=None
    )
    async def touch(disable: bool = False) -> None:
        rows["updated_at"] = int(rows["updated_at"]) + 1  # type: ignore[call-overload]
        if disable:
            rows["status"] = "disabled"

    from testing.helpers import Caller

    @app.middleware("http")
    async def with_caller(request, call_next):  # type: ignore[no-untyped-def]
        request.state.caller = Caller()
        return await call_next(request)

    async with client(app) as c:
        await c.post("/touch")
        assert written == []
        await c.post("/touch?disable=true")
    (record,) = written
    assert record.changed_fields == ["status"]
    assert record.new_values == {"status": "disabled"}


def _app_with(handler_factory):  # type: ignore[no-untyped-def]
    from fastapi import FastAPI

    from testing.helpers import Caller

    app = FastAPI()
    app.state.session_factory = object()

    @app.middleware("http")
    async def with_caller(request, call_next):  # type: ignore[no-untyped-def]
        request.state.caller = Caller()
        return await call_next(request)

    handler_factory(app)
    return app


async def test_an_entity_that_cannot_be_read_after_the_change_does_not_fail_the_request(
    written: list[AuditRecord],
) -> None:
    from audit_core import audited

    state = {"n": 0, "changed": False}

    async def load() -> object:
        state["n"] += 1
        return {"a": 1} if state["n"] == 1 else 42  # the second read gives something with no fields

    def make(app):  # type: ignore[no-untyped-def]
        @app.post("/x")
        @audited(entity="thing", action="update", load=load, entity_uid=None)
        async def change() -> None:
            state["changed"] = True

    with capture_logs() as logs:
        async with client(_app_with(make)) as c:
            response = await c.post("/x")
    assert response.status_code == 200
    assert state["changed"] is True
    assert written == []
    assert [e["stage"] for e in logs if e["event"] == "audit_record_failed"] == ["after_snapshot"]


async def test_a_tenant_that_is_not_an_id_does_not_fail_the_request(
    written: list[AuditRecord],
) -> None:
    from audit_core import audited

    def make(app):  # type: ignore[no-untyped-def]
        @app.post("/x")
        @audited(
            entity="thing",
            action="create",
            load=lambda result: result,
            entity_uid=None,
            tenant_uid="code",
        )
        async def create() -> dict[str, str]:
            return {"code": "ACME"}  # a tenant code, not a tenant uid

    async with client(_app_with(make)) as c:
        response = await c.post("/x")
    assert response.status_code == 200
    (record,) = written
    assert record.tenant_uid is None


async def test_a_call_that_finds_nothing_before_and_after_records_nothing(
    written: list[AuditRecord],
) -> None:
    from audit_core import audited

    async def load() -> None:
        return None

    def make(app):  # type: ignore[no-untyped-def]
        @app.delete("/x", status_code=204)
        @audited(entity="thing", action="delete", load=load, entity_uid=None)
        async def delete() -> None:
            return None

    async with client(_app_with(make)) as c:
        response = await c.delete("/x")
    assert response.status_code == 204
    assert written == []


async def test_a_loader_that_raises_http_error_does_not_block_the_route(
    written: list[AuditRecord],
) -> None:
    """The loader is audit code: even a 404 it raises is not the route's answer."""
    from fastapi import HTTPException

    from audit_core import audited

    ran = []

    async def load() -> None:
        raise HTTPException(404, "not_found")

    def make(app):  # type: ignore[no-untyped-def]
        @app.post("/x")
        @audited(entity="thing", action="update", load=load, entity_uid=None)
        async def change() -> None:
            ran.append(1)

    async with client(_app_with(make)) as c:
        response = await c.post("/x")
    assert response.status_code == 200
    assert ran == [1]  # the handler ran
    assert written == []


async def test_a_loader_that_fails_before_the_change_does_not_block_the_route(
    written: list[AuditRecord],
) -> None:
    from audit_core import audited

    ran = []

    async def load() -> None:
        raise RuntimeError("secret detail that must not be logged or returned")

    def make(app):  # type: ignore[no-untyped-def]
        @app.post("/x")
        @audited(entity="thing", action="update", load=load, entity_uid=None)
        async def change() -> None:
            ran.append(1)

    with capture_logs() as logs:
        async with client(_app_with(make)) as c:
            response = await c.post("/x")
    assert response.status_code == 200 and "secret detail" not in response.text
    assert ran == [1]  # the route ran; there was no "before" to compare, so nothing is recorded
    assert written == []
    [lost] = [e for e in logs if e["event"] == "audit_record_failed"]
    assert lost["stage"] == "before_snapshot" and lost["error_type"] == "RuntimeError"
    assert "secret detail" not in repr(logs)


async def test_a_handler_that_takes_the_request_itself_still_gets_it_and_is_audited(
    written: list[AuditRecord],
) -> None:
    """FastAPI injects one Request per route: the decorator must reuse the handler's own and not
    add a second that wins (the handler then failed with a missing argument: a 500)."""
    from audit_core import audited

    rows = {"status": "pending"}
    seen: list[str] = []

    async def load() -> dict[str, str]:
        return dict(rows)

    def make(app):  # type: ignore[no-untyped-def]
        @app.post("/approve")
        @audited(entity="task", action="approve", load=load, entity_uid=None)
        async def approve(request: Request, note: str = "") -> dict[str, str]:
            seen.append(request.url.path)  # the handler really got a request
            rows["status"] = "approved"
            return {"ok": note}

    async with client(_app_with(make)) as c:
        response = await c.post("/approve?note=fine")
    assert response.status_code == 200 and response.json() == {"ok": "fine"}
    assert seen == ["/approve"]
    (record,) = written
    assert record.action == "approve" and record.changed_fields == ["status"]
    assert record.route == "POST /approve"


async def test_a_handler_that_takes_the_request_and_a_session_dependency_still_works(
    written: list[AuditRecord],
) -> None:
    from audit_core import audited

    rows = {"n": 0}

    async def load() -> dict[str, int]:
        return dict(rows)

    def make(app):  # type: ignore[no-untyped-def]
        @app.post("/x")
        @audited(entity="thing", action="update", load=load, entity_uid=None, session=_fake_session)
        async def change(request: Request) -> dict[str, str]:
            rows["n"] += 1
            return {"path": request.url.path}

    async with client(_app_with(make)) as c:
        response = await c.post("/x")
    assert response.status_code == 200 and response.json() == {"path": "/x"}
    assert len(written) == 1


async def test_a_connection_error_on_the_write_is_an_audit_write_error() -> None:
    from audit_core import write_record

    class Broken:
        def __call__(self) -> object:
            raise ConnectionRefusedError("db down")

    record = AuditRecord(action="update", entity_type="x", actor=_actor())
    with pytest.raises(AuditWriteError):
        await write_record(Broken(), record)  # type: ignore[arg-type]


def _actor():  # type: ignore[no-untyped-def]
    from audit_core import Actor

    return Actor(user_uid=ACTOR, service=None)


def test_the_loader_is_required_because_it_is_where_the_record_is_cut_down() -> None:
    with pytest.raises(TypeError):
        decorator_module.audited(entity="x", action="create")  # type: ignore[call-arg]
    with pytest.raises(ValueError):
        decorator_module.audited(entity="x", action="create", load=None)  # type: ignore[arg-type]


async def test_a_failing_audit_never_changes_what_the_client_is_told(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Same status and body whether or not the audit worked."""

    async def failing_write(target: object, record: AuditRecord) -> None:
        raise AuditWriteError

    async with client(build_app(Store(), Caller())) as c:
        healthy = await c.post("/things", json={"name": "n"})
    monkeypatch.setattr(decorator_module, "write_record", failing_write)
    async with client(build_app(Store(), Caller())) as c:
        degraded = await c.post("/things", json={"name": "n"})
    assert (degraded.status_code, set(degraded.json())) == (
        healthy.status_code,
        set(healthy.json()),
    )


async def test_a_handler_that_takes_the_request_itself_still_receives_it(
    written: list[AuditRecord],
) -> None:
    """FastAPI injects one Request per route: the decorator's own must not take the handler's."""
    from audit_core import audited

    seen: dict[str, object] = {}
    state = {"n": 0}

    async def load() -> object:
        state["n"] += 1
        return {"a": state["n"]}

    def make(app):  # type: ignore[no-untyped-def]
        @app.post("/x")
        @audited(entity="thing", action="update", load=load, entity_uid=None)
        async def change(request: Request) -> None:
            seen["request"] = request

    async with client(_app_with(make)) as c:
        response = await c.post("/x")
    assert response.status_code == 200
    assert isinstance(seen["request"], Request)
