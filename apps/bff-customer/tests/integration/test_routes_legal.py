"""GET /legal/{slug} (app.routes.legal).

Author: Mehzabeen Malik
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from app.legal import service
from app.legal.config import LegalDocumentConfig
from app.main import app
from fastapi.testclient import TestClient
from shared_api.schemas import LegalDocument, LegalSection


class FakeSource:
    name = "fake"

    async def fetch(self, config: LegalDocumentConfig) -> LegalDocument:
        return LegalDocument(
            slug=config.slug,
            title="McKesson Website Terms of Use",
            last_updated="May 12, 2023",
            sections=[LegalSection(heading="1. Introduction", html="<p>Text</p>")],
        )


@pytest.fixture(autouse=True)
def fake_source(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setitem(service.SOURCES, "fake", FakeSource())
    monkeypatch.setenv("LEGAL_CONTENT_SOURCE", "fake")
    service.clear_cache()
    yield
    service.clear_cache()


def test_returns_the_document_without_sign_in() -> None:
    with TestClient(app) as client:
        response = client.get("/legal/terms-of-use")
    assert response.status_code == 200
    assert response.json() == {
        "slug": "terms-of-use",
        "title": "McKesson Website Terms of Use",
        "lastUpdated": "May 12, 2023",
        "sections": [{"heading": "1. Introduction", "html": "<p>Text</p>"}],
        "embedUrl": None,
    }
    assert response.headers["cache-control"] == "public, max-age=300"


def test_unknown_documents_are_not_found() -> None:
    with TestClient(app) as client:
        assert client.get("/legal/cookies").status_code == 404


def test_unavailable_documents_get_the_error_envelope_with_a_reference() -> None:
    with TestClient(app) as client:
        response = client.get("/legal/privacy-notice", headers={"x-request-id": "ref-123"})
    assert response.status_code == 503
    body = response.json()
    assert body["error"]["code"] == "content_unavailable"
    assert body["error"]["reference"] == "ref-123"


def test_do_not_sell_is_the_onetrust_form_to_embed() -> None:
    with TestClient(app) as client:
        response = client.get("/legal/do-not-sell")
    assert response.status_code == 200
    body = response.json()
    assert body["title"] == "Do Not Sell My Information"
    assert body["sections"] == []
    assert body["embedUrl"].startswith("https://privacyportal.onetrust.com/webform/")
