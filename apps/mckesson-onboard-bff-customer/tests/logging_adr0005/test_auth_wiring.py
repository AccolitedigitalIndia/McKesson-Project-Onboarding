"""The real bff-customer app: who and what gets bound into the logs for an authenticated request."""

from __future__ import annotations

import io
import json

from app.main import app  # imported at collection: its startup calls configure_logging()
from fastapi.testclient import TestClient

from .conftest import field, json_lines


def _app_client() -> TestClient:
    return TestClient(app)


def test_authenticated_request_logs_idp_user_id_and_never_the_email(
    log_output: io.StringIO, mock_jwt_headers: dict[str, str]
) -> None:
    response = _app_client().get("/me", headers=mock_jwt_headers)
    done = next(e for e in json_lines(log_output) if e.get("event") == "request_completed")
    assert done["idp_user_id"]
    assert "user_id" not in done  # the internal iam.user.user_id is not resolved yet
    assert "@" not in json.dumps(done)
    assert response.headers["x-request-id"] == done["request_id"]


def test_customer_route_logs_the_customer_id_from_the_path_not_as_a_tenant_id(
    log_output: io.StringIO, mock_jwt_headers: dict[str, str]
) -> None:
    _app_client().get("/customer/cust-patel-ophthalmology", headers=mock_jwt_headers)
    done = next(
        e
        for e in json_lines(log_output)
        if e.get("event") == "request_completed" and "customer" in str(field(e, "path"))
    )
    # the path value is a client-supplied customer slug, not a tenant uid: it is not a tenant_id
    assert done["attributes"]["customer_id"] == "cust-patel-ophthalmology"
    assert "tenant_id" not in done and done["idp_user_id"]


def test_unauthenticated_request_is_not_tagged_with_an_identity(log_output: io.StringIO) -> None:
    response = _app_client().get("/me")
    done = next(e for e in json_lines(log_output) if e.get("event") == "request_completed")
    assert response.status_code == 401
    assert "idp_user_id" not in done and "tenant_id" not in done


def test_the_bearer_token_never_reaches_the_logs(
    log_output: io.StringIO, mock_jwt_headers: dict[str, str]
) -> None:
    _app_client().get("/me", headers=mock_jwt_headers)
    token = mock_jwt_headers["Authorization"].split(" ", 1)[1]
    assert token not in log_output.getvalue()


def test_cors_exposes_the_correlation_header_to_the_browser() -> None:
    response = _app_client().options(
        "/me",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "traceparent,x-request-id",
        },
    )
    assert response.status_code == 200
    allowed = response.headers["access-control-allow-headers"].lower()
    assert "traceparent" in allowed and "x-request-id" in allowed
    actual = _app_client().get("/health", headers={"Origin": "http://localhost:5173"})
    assert "x-request-id" in actual.headers["access-control-expose-headers"].lower()
