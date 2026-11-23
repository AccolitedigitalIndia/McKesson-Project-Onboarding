import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy.exc import IntegrityError

from app.errors import ApiError, map_integrity_error, register_error_handlers


class _Orig(Exception):
    def __init__(self, constraint: str | None) -> None:
        super().__init__('duplicate key value violates "SELECT secret FROM x"')
        self.constraint_name = constraint


def _err(constraint: str | None) -> IntegrityError:
    return IntegrityError("INSERT ...", {"email": "p@x.com"}, _Orig(constraint))


@pytest.mark.parametrize(
    ("constraint", "status", "code"),
    [
        ("user_idp_uk", 409, "idp_conflict"),
        ("user_tenant_type_match", 422, "tenant_mismatch"),
        ("user_tenant_tenant_fk", 422, "tenant_mismatch"),
        ("user_tenant_pair_uk", 409, "already_member"),
        ("user_tenant_created_by_fk", 422, "invalid_actor"),
        ("user_tenant_updated_by_fk", 422, "invalid_actor"),
        ("user_type_ck", 422, "invalid_user"),
        ("user_status_ck", 422, "invalid_user"),
        ("user_idp_pair_ck", 422, "invalid_user"),
        ("user_created_by_fk", 422, "invalid_actor"),
        ("user_updated_by_fk", 422, "invalid_actor"),
    ],
)
def test_map_integrity_error_known_constraints(constraint: str, status: int, code: str) -> None:
    mapped = map_integrity_error(_err(constraint))
    assert (mapped.status_code, mapped.code) == (status, code)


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
