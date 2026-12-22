"""A tiny app with audited routes, and a recorder in place of the database."""

from __future__ import annotations

import uuid
from typing import Annotated, Any

import httpx
from fastapi import Depends, FastAPI, Request
from pydantic import BaseModel

from audit_core import audited

ACTOR = uuid.UUID("00000000-0000-0000-0000-0000000000a1")
THING = uuid.UUID("00000000-0000-0000-0000-0000000000c1")


class Caller:
    """What the authorization interceptor leaves on ``request.state.caller``."""

    def __init__(
        self,
        user_uid: uuid.UUID | None = ACTOR,
        *,
        trusted_service: bool = False,
        service_name: str | None = None,
    ) -> None:
        self.user_uid = user_uid
        self.trusted_service = trusted_service
        self.service_name = service_name
        self.idp_user_id = "00uTEST"
        self.session_uid = None


class Store:
    """A thing the routes change (stands in for a table)."""

    def __init__(self) -> None:
        self.rows: dict[uuid.UUID, dict[str, Any]] = {
            THING: {"uid": THING, "status": "active", "name": "a", "password_hash": "x"}
        }


class Body(BaseModel):
    name: str | None = None
    reason: str | None = None


def load_result(result: dict[str, Any]) -> dict[str, Any]:
    """What a create route returned, as the record of it."""
    return result


def build_app(store: Store, caller: Caller | None = None) -> FastAPI:
    app = FastAPI()
    app.state.session_factory = object()  # never used: the tests replace write_record

    async def put_caller(request: Request) -> None:
        if caller is not None:
            request.state.caller = caller

    app.router.dependencies.append(Depends(put_caller))

    async def load(uid: uuid.UUID) -> dict[str, Any] | None:
        row = store.rows.get(uid)
        return None if row is None else dict(row)

    @app.patch("/things/{uid}")
    @audited(entity="thing", action="update", load=load, redact_fields=("name",))
    async def update(uid: uuid.UUID, body: Body) -> dict[str, str]:
        if body.name == "boom":
            raise RuntimeError("handler failed")
        if body.name is not None:
            store.rows[uid]["name"] = body.name
        return {"ok": "1"}

    @app.post("/things/{uid}/disable", status_code=204)
    @audited(entity="thing", action="status_change", load=load)
    async def disable(uid: uuid.UUID) -> None:
        store.rows[uid]["status"] = "disabled"

    @app.post("/things")
    @audited(entity="thing", action="create", load=load_result)
    async def create(body: Body) -> dict[str, Any]:
        new = uuid.uuid4()
        store.rows[new] = {"uid": new, "status": "active", "name": body.name}
        return dict(store.rows[new])

    @app.post("/things/{uid}/override")
    @audited(
        entity="thing",
        action="override",
        load=load,
        reason=lambda ctx: ctx.kwargs["body"].reason,
    )
    async def override(uid: uuid.UUID, body: Body, who: Annotated[str, "kept"] = "x") -> None:
        store.rows[uid]["status"] = "overridden"

    return app


def client(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
