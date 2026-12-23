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
from mckesson_db.portal_settings import DocumentRule, WizardSettings

_STEPS = [
    {
        "key": "business_info",
        "title": "Business information",
        "kind": "questions",
        "questions": [
            {"field_key": "legal_name", "label": "Legal name", "required": True},
            {"field_key": "dea_number", "label": "DEA number", "required": False},
        ],
        "documents": [],
    },
    {
        "key": "licences",
        "title": "Licences",
        "kind": "documents",
        "questions": [],
        "documents": [
            {"document_type": "state_license_copy", "required": True, "label": "State license copy"}
        ],
    },
]


def _saved_intake(settings: WizardSettings | None) -> Callable[[str], object]:
    async def fake(customer_type: str) -> WizardSettings | None:
        return settings

    return fake


# --------------------------------------------------------------------------------- upload rules
def test_upload_rules_are_empty_with_no_database(mock_jwt_headers: dict[str, str]) -> None:
    # No database in the unit tests: there are no published rules to list.
    with TestClient(app) as client:
        r = client.get("/settings/document-upload", headers=mock_jwt_headers)
    assert r.status_code == 200
    assert r.json() == {"documentTypes": []}


def test_upload_rules_are_listed_per_document_type(
    monkeypatch: pytest.MonkeyPatch, mock_jwt_headers: dict[str, str]
) -> None:
    saved = [
        DocumentRule(
            type_key="w_9",
            name="W-9",
            version_no=3,
            max_file_bytes=2_000_000,
            content_type_rule="^(application/pdf|image/png)$",
        ),
        DocumentRule(
            type_key="bank_statement",
            name="Bank statement",
            version_no=1,
            max_file_bytes=10_000_000,
            content_type_rule="^(application/pdf)$",
        ),
    ]

    async def fake() -> list[DocumentRule]:
        return saved

    monkeypatch.setattr(settings_routes, "current_upload_rules", fake)
    with TestClient(app) as client:
        r = client.get("/settings/document-upload", headers=mock_jwt_headers)
    assert r.status_code == 200
    assert r.json() == {
        "documentTypes": [
            {
                "documentType": "w_9",
                "name": "W-9",
                "versionNo": 3,
                "maxFileBytes": 2_000_000,
                "allowedContentTypes": ["application/pdf", "image/png"],
                "allowedExtensions": [".pdf", ".png"],
            },
            {
                "documentType": "bank_statement",
                "name": "Bank statement",
                "versionNo": 1,
                "maxFileBytes": 10_000_000,
                "allowedContentTypes": ["application/pdf"],
                "allowedExtensions": [".pdf"],
            },
        ]
    }


def test_upload_rules_need_a_signed_in_user() -> None:
    with TestClient(app) as client:
        assert client.get("/settings/document-upload").status_code == 401


# ------------------------------------------------------------------------------- intake settings
def test_intake_settings_are_returned_as_saved(
    monkeypatch: pytest.MonkeyPatch, mock_jwt_headers: dict[str, str]
) -> None:
    saved = WizardSettings(customer_type="independent_pharmacy", version_no=2, steps=_STEPS)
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
    assert first["questions"][1]["helpText"] is None
    assert body["steps"][1]["documents"][0]["documentType"] == "state_license_copy"


def test_intake_settings_are_asked_for_by_customer_type(
    monkeypatch: pytest.MonkeyPatch, mock_jwt_headers: dict[str, str]
) -> None:
    asked: list[str] = []

    async def fake(customer_type: str) -> WizardSettings | None:
        asked.append(customer_type)
        return WizardSettings(customer_type=customer_type, version_no=1, steps=_STEPS)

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
    broken = WizardSettings(
        customer_type="gpo", version_no=1, steps=[{"key": "x", "kind": "not_a_kind"}]
    )
    monkeypatch.setattr(settings_routes, "current_intake_settings", _saved_intake(broken))
    with TestClient(app) as client:
        r = client.get("/settings/intake", params={"customerType": "gpo"}, headers=mock_jwt_headers)
    assert r.status_code == 503
