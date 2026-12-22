"""A denied request gets the standard envelope with a reference, and is logged once (E5, AC3)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from mckesson_logging import AccessDenied, CorrelationMiddleware, register_access_denied_handler
from structlog.testing import capture_logs


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.add_middleware(CorrelationMiddleware)
    register_access_denied_handler(app)

    @app.get("/denied")
    async def denied() -> None:
        raise AccessDenied(reason="not_staff")

    @app.get("/already-logged")
    async def already_logged() -> None:
        raise AccessDenied(reason="missing_permission", logged=True)

    @app.get("/role")
    async def role() -> None:
        raise HTTPException(status_code=403, detail="role_not_permitted")

    @app.get("/prose")
    async def prose() -> None:
        raise HTTPException(status_code=403, detail="Mary Smith may not see Acme's file")

    @app.get("/missing")
    async def missing() -> None:
        raise HTTPException(status_code=404, detail="Not found")

    @app.get("/auth")
    async def auth() -> None:
        raise HTTPException(status_code=401, detail="Not authenticated", headers={"X-A": "b"})

    return TestClient(app, raise_server_exceptions=False)


def _denials(logs: list[dict[str, object]]) -> list[dict[str, object]]:
    return [e for e in logs if e["event"] == "access_denied"]


def test_a_denial_has_the_envelope_and_the_reference_matches_the_response_header(
    client: TestClient,
) -> None:
    response = client.get("/denied", headers={"X-Request-ID": "req-123"})
    assert response.status_code == 403
    error = response.json()["error"]
    assert error["code"] == "access_denied"
    assert error["reference"] == "req-123" == response.headers["x-request-id"]
    assert "quote the reference" in error["message"]


def test_the_old_detail_is_kept_because_screens_branch_on_it(client: TestClient) -> None:
    body = client.get("/role").json()
    assert body["detail"] == "role_not_permitted"
    assert body["error"]["code"] == "access_denied"


def test_a_denial_is_logged_once_with_a_reason_and_the_route(client: TestClient) -> None:
    with capture_logs() as logs:
        client.get("/denied")
    denied = _denials(logs)
    assert len(denied) == 1
    assert denied[0]["reason"] == "not_staff"
    assert denied[0]["route"] == "/denied"
    assert denied[0]["method"] == "GET"


def test_a_denial_the_guard_already_logged_is_not_logged_twice(client: TestClient) -> None:
    with capture_logs() as logs:
        response = client.get("/already-logged")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "access_denied"
    assert _denials(logs) == []


def test_a_plain_403_is_logged_and_a_code_like_detail_becomes_the_reason(
    client: TestClient,
) -> None:
    with capture_logs() as logs:
        client.get("/role")
    assert _denials(logs)[0]["reason"] == "role_not_permitted"


def test_free_text_in_a_detail_never_becomes_the_reason(client: TestClient) -> None:
    with capture_logs() as logs:
        client.get("/prose")
    assert _denials(logs)[0]["reason"] == "forbidden"
    assert "Mary Smith" not in repr(logs)


def test_other_errors_are_left_exactly_as_they_were(client: TestClient) -> None:
    not_found = client.get("/missing")
    assert (not_found.status_code, not_found.json()) == (404, {"detail": "Not found"})
    unauthorized = client.get("/auth")
    assert unauthorized.status_code == 401
    assert unauthorized.json() == {"detail": "Not authenticated"}
    assert unauthorized.headers["x-a"] == "b"


_REFUSAL_CALL = re.compile(
    r"\blog\.(warning|error|exception|critical)\(\s*(?:event=)?[\"'](access_denied|auth_refused)[\"']"
)


def test_no_refusal_line_is_written_above_info_unless_it_is_an_outage() -> None:
    """A refused caller is INFO (outcome denied). Only a failure to decide (outcome failure,
    ERROR) may be higher: the repo has no ``access_denied`` / ``auth_refused`` at WARNING."""
    root = Path(__file__).resolve().parents[4]
    checked = 0
    offenders: list[str] = []
    for top in ("apps", "packages", "services"):
        for path in (root / top).rglob("*.py"):
            if any(
                part in {"tests", "itests", "testing", ".venv", "node_modules"}
                for part in path.parts
            ):
                continue
            text = path.read_text(encoding="utf-8")
            for match in _REFUSAL_CALL.finditer(text):
                checked += 1
                level = match.group(1)
                call = text[match.start() : match.start() + 400]
                if level == "error" and 'outcome="failure"' in call:
                    continue
                offenders.append(f"{path.relative_to(root)}: log.{level}({match.group(2)!r})")
    if checked == 0:
        pytest.skip("the sources of the other projects are not in this checkout")
    assert offenders == []
