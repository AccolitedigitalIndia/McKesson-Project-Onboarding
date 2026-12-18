"""GET /settings/intake and GET /settings/document-upload (MK2-03-02).

What an administrator saved reaches the customer: the intake wizard builds its steps from the first,
the upload zone checks a file against the second. The unit tests run with no database
(``_no_database`` in conftest), so a saved setting is supplied by replacing the store the routes
read through; the SQL itself is covered in ``itests/``.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from app.main import app
from app.routes import settings as settings_routes
from fastapi.testclient import TestClient
from mckesson_db.portal_settings import IntakeSettings, UploadSettings

_STEPS = [
    {
        "key": "business_info",
        "title": "Business information",
        "description": None,
        "kind": "questions",
        "questions": [
            {"field_key": "legal_name", "label": "Legal name", "required": True, "help_text": None},
            {
                "field_key": "dea_number",
                "label": "DEA number",
                "required": False,
                "help_text": "9 characters",
            },
        ],
        "documents": [],
    },
    {
        "key": "licences",
        "title": "Licences",
        "kind": "documents",
        "questions": [],
        "documents": [{"document_type": "state_license_copy", "required": True, "label": None}],
    },
]


def _saved_intake(settings: IntakeSettings | None) -> Callable[[str], object]:
    async def fake(customer_type: str) -> IntakeSettings | None:
        return settings

    return fake


# --------------------------------------------------------------------------------- upload rules
def test_upload_rules_are_the_built_in_ones_with_no_saved_settings(
    mock_jwt_headers: dict[str, str],
) -> None:
    with TestClient(app) as client:
        r = client.get("/settings/document-upload", headers=mock_jwt_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["versionNo"] == 0
    assert body["maxFileBytes"] == 10_000_000
    assert body["allowedContentTypes"] == [
        "application/pdf",
        "application/msword",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "image/png",
        "image/jpeg",
    ]
    assert body["allowedExtensions"] == [".pdf", ".doc", ".docx", ".png", ".jpg", ".jpeg"]


def test_upload_rules_follow_what_was_saved(
    monkeypatch: pytest.MonkeyPatch, mock_jwt_headers: dict[str, str]
) -> None:
    saved = UploadSettings(
        version_no=3,
        max_file_bytes=2_000_000,
        allowed_content_types=("application/pdf", "image/png"),
    )

    async def fake() -> UploadSettings:
        return saved

    monkeypatch.setattr(settings_routes, "current_upload_settings", fake)
    with TestClient(app) as client:
        r = client.get("/settings/document-upload", headers=mock_jwt_headers)
    assert r.status_code == 200
    assert r.json() == {
        "versionNo": 3,
        "maxFileBytes": 2_000_000,
        "allowedContentTypes": ["application/pdf", "image/png"],
        "allowedExtensions": [".pdf", ".png"],
    }


def test_upload_rules_need_a_signed_in_user() -> None:
    with TestClient(app) as client:
        assert client.get("/settings/document-upload").status_code == 401


# ------------------------------------------------------------------------------- intake settings
def test_intake_settings_are_returned_as_saved(
    monkeypatch: pytest.MonkeyPatch, mock_jwt_headers: dict[str, str]
) -> None:
    saved = IntakeSettings(customer_type="independent_pharmacy", version_no=2, steps=_STEPS)
    monkeypatch.setattr(settings_routes, "current_intake_settings", _saved_intake(saved))
    with TestClient(app) as client:
        r = client.get(
            "/settings/intake",
            params={"customerType": "independent_pharmacy"},
            headers=mock_jwt_headers,
        )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["customerType"] == "independent_pharmacy"
    assert body["versionNo"] == 2
    assert [s["key"] for s in body["steps"]] == ["business_info", "licences"]
    first = body["steps"][0]
    assert first["kind"] == "questions"
    assert [q["fieldKey"] for q in first["questions"]] == ["legal_name", "dea_number"]
    assert first["questions"][1]["helpText"] == "9 characters"
    assert body["steps"][1]["documents"][0]["documentType"] == "state_license_copy"


def test_intake_settings_are_asked_for_by_customer_type(
    monkeypatch: pytest.MonkeyPatch, mock_jwt_headers: dict[str, str]
) -> None:
    asked: list[str] = []

    async def fake(customer_type: str) -> IntakeSettings | None:
        asked.append(customer_type)
        return IntakeSettings(customer_type=customer_type, version_no=1, steps=_STEPS)

    monkeypatch.setattr(settings_routes, "current_intake_settings", fake)
    with TestClient(app) as client:
        client.get("/settings/intake", params={"customerType": "gpo"}, headers=mock_jwt_headers)
    assert asked == ["gpo"]


def test_a_customer_type_with_no_saved_settings_is_a_404(
    mock_jwt_headers: dict[str, str],
) -> None:
    # No database in the unit tests: nothing was ever saved.
    with TestClient(app) as client:
        r = client.get(
            "/settings/intake", params={"customerType": "ltc_facility"}, headers=mock_jwt_headers
        )
    assert r.status_code == 404
    assert "not configured" in r.json()["detail"]


def test_an_unknown_customer_type_is_refused(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(app) as client:
        r = client.get(
            "/settings/intake", params={"customerType": "wholesaler"}, headers=mock_jwt_headers
        )
    assert r.status_code == 422


def test_the_customer_type_is_required(mock_jwt_headers: dict[str, str]) -> None:
    with TestClient(app) as client:
        assert client.get("/settings/intake", headers=mock_jwt_headers).status_code == 422


def test_intake_settings_need_a_signed_in_user() -> None:
    with TestClient(app) as client:
        r = client.get("/settings/intake", params={"customerType": "gpo"})
    assert r.status_code == 401


def test_saved_settings_that_no_longer_fit_the_contract_are_a_503_not_half_an_answer(
    monkeypatch: pytest.MonkeyPatch, mock_jwt_headers: dict[str, str]
) -> None:
    broken = IntakeSettings(
        customer_type="gpo", version_no=1, steps=[{"key": "x", "kind": "not_a_kind"}]
    )
    monkeypatch.setattr(settings_routes, "current_intake_settings", _saved_intake(broken))
    with TestClient(app) as client:
        r = client.get("/settings/intake", params={"customerType": "gpo"}, headers=mock_jwt_headers)
    assert r.status_code == 503
