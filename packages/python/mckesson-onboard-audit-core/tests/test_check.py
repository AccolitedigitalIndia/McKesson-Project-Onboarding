from __future__ import annotations

import pytest
from fastapi import FastAPI

from audit_core import AuditConfigError, assert_audited_routes_declared, audited
from testing.helpers import Store, build_app


def test_an_audited_route_without_an_authorization_declaration_stops_the_start() -> None:
    with pytest.raises(AuditConfigError):
        assert_audited_routes_declared(build_app(Store()))


def test_an_app_without_audited_routes_passes() -> None:
    assert_audited_routes_declared(FastAPI())


def test_an_audited_route_with_a_declaration_passes() -> None:
    app = FastAPI()

    @app.post("/x")
    @audited(entity="x", action="create", load=lambda result: result)
    async def create() -> dict[str, str]:
        return {"a": "b"}

    # the authorization decorators set this attribute on the function they decorate
    create.__authz_declaration__ = object()  # type: ignore[attr-defined]
    assert_audited_routes_declared(app)
