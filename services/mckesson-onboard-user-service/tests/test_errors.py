import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy.exc import DBAPIError, IntegrityError
from structlog.testing import capture_logs

from app.errors import (
    ACTOR_FOREIGN_KEYS,
    ApiError,
    actor_not_found_error,
    map_integrity_error,
    register_error_handlers,
)


class _Orig(Exception):
    def __init__(self, constraint: str | None) -> None:
        super().__init__('duplicate key value violates "SELECT secret FROM x"')
        self.constraint_name = constraint


def _err(constraint: str | None) -> IntegrityError:
    return IntegrityError("INSERT ...", {"email": "p@x.com"}, _Orig(constraint))


@pytest.mark.parametrize(
    ("constraint", "status", "code"),
    [
        ("user_addon_info_okta_user_id_idx", 409, "okta_id_conflict"),
        ("user_tenant_type_match", 422, "tenant_mismatch"),
        ("user_tenant_tenant_fk", 422, "tenant_mismatch"),
        ("user_tenant_pair_uk", 409, "already_member"),
        ("user_tenant_created_by_fk", 422, "invalid_actor"),
        ("user_tenant_updated_by_fk", 422, "invalid_actor"),
        ("user_type_ck", 422, "invalid_user"),
        ("user_status_ck", 422, "invalid_user"),
        ("user_created_by_fk", 422, "invalid_actor"),
        ("user_updated_by_fk", 422, "invalid_actor"),
    ],
)
def test_map_integrity_error_known_constraints(constraint: str, status: int, code: str) -> None:
    mapped = map_integrity_error(_err(constraint))
    assert (mapped.status_code, mapped.code) == (status, code)


@pytest.mark.parametrize("constraint", sorted(ACTOR_FOREIGN_KEYS))
def test_an_audit_column_foreign_key_is_actor_not_found(constraint: str) -> None:
    with capture_logs() as logs:
        mapped = actor_not_found_error(_err(constraint))
    assert mapped is not None
    assert (mapped.status_code, mapped.code) == (422, "actor_not_found")
    assert [(e["event"], e["log_level"], e["constraint"]) for e in logs] == [
        ("actor_not_found", "warning", constraint)
    ]


@pytest.mark.parametrize("constraint", ["tenant_code_uk", "tenant_id_value_uk", "other", None])
def test_any_other_violation_is_not_an_actor_error(constraint: str | None) -> None:
    assert actor_not_found_error(_err(constraint)) is None


@pytest.mark.parametrize(
    "constraint",
    [
        "tenant_created_by_fk",
        "tenant_updated_by_fk",
        "tenant_id_created_by_fk",
        "tenant_id_updated_by_fk",
        "user_addon_info_created_by_fk",
        "user_addon_info_updated_by_fk",
    ],
)
def test_map_integrity_error_maps_the_tenant_audit_keys_to_actor_not_found(
    constraint: str,
) -> None:
    mapped = map_integrity_error(_err(constraint))
    assert (mapped.status_code, mapped.code) == (422, "actor_not_found")


def test_map_integrity_error_unknown_is_500_generic() -> None:
    mapped = map_integrity_error(_err("something_else"))
    assert (mapped.status_code, mapped.code) == (500, "database_error")
    assert "SELECT" not in mapped.message and "p@x.com" not in mapped.message


def test_validation_error_body_does_not_echo_email() -> None:
    class Body(BaseModel):
        n: int

    app = FastAPI()
    register_error_handlers(app)

    @app.post("/x")
    async def x(body: Body) -> None: ...

    response = TestClient(app).post("/x", json={"n": "secret@x.com"})
    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"
    assert "secret@x.com" not in response.text


def test_api_error_handler_body() -> None:
    app = FastAPI()
    register_error_handlers(app)

    @app.get("/x")
    async def x() -> None:
        raise ApiError(404, "not_found", "User not found")

    response = TestClient(app).get("/x")
    assert response.status_code == 404
    assert response.json() == {"code": "not_found", "message": "User not found"}


def test_an_unhandled_error_is_the_shared_envelope_with_a_reference_and_is_logged() -> None:
    from authz_core import public

    from app.config import Settings
    from app.main import create_app

    app = create_app(
        Settings(
            database_url="postgresql://u:p@localhost:1/none",
            service_tokens={"bff-internal": "t" * 24},
        )
    )

    @app.get("/boom")
    @public
    async def boom() -> None:
        raise RuntimeError("secret detail")

    with capture_logs() as logs:
        response = TestClient(app, raise_server_exceptions=False).get("/boom")
    assert response.status_code == 500
    error = response.json()["error"]
    assert error["code"] == "internal_error"
    assert error["reference"] == response.headers["x-request-id"]
    assert "secret detail" not in response.text
    # the shared correlation middleware logs it; this service adds no catch-all of its own
    assert [e["event"] for e in logs].count("unhandled_exception") == 1


class _Aborted(Exception):
    def __init__(self, sqlstate: str) -> None:
        super().__init__("the driver's own text, which can hold data")
        self.sqlstate = sqlstate


@pytest.mark.parametrize(
    ("sqlstate", "status", "body_code"),
    [("40P01", 409, "retry"), ("40001", 409, "retry"), ("23505", 500, "internal_error")],
)
def test_a_collision_the_database_aborted_is_a_409_retry_and_any_other_database_error_a_500(
    sqlstate: str, status: int, body_code: str
) -> None:
    from mckesson_logging import CorrelationMiddleware

    app = FastAPI()
    app.add_middleware(CorrelationMiddleware)
    register_error_handlers(app)

    @app.get("/boom")
    async def boom() -> None:
        raise DBAPIError("UPDATE ...", {"email": "p@x.com"}, _Aborted(sqlstate))

    response = TestClient(app, raise_server_exceptions=False).get("/boom")

    assert response.status_code == status
    body = response.json()
    assert (body["code"] if "code" in body else body["error"]["code"]) == body_code
    assert "p@x.com" not in response.text and "UPDATE" not in response.text
