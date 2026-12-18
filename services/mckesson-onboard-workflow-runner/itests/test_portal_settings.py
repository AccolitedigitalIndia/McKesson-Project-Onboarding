"""The intake and document upload settings routes (MK2-03-02): save, update, read back, and the
refusals. Each test runs in a rolled-back savepoint, like the rest of the itests."""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncConnection

from itests.helpers import (  # noqa: F401  (fixtures)
    build_client,
    db,
)

INTAKE = "/configurator/settings/intake/independent_pharmacy"
UPLOAD = "/configurator/settings/document-upload"


def _intake_body() -> dict[str, Any]:
    return {
        "steps": [
            {
                "key": "business",
                "title": "Business details",
                "kind": "questions",
                "questions": [{"field_key": "legal_name", "label": "Legal name", "required": True}],
            },
            {
                "key": "licences",
                "title": "Licences",
                "kind": "documents",
                "documents": [{"document_type": "w_9", "required": True}],
            },
        ]
    }


async def test_intake_settings_are_saved_then_updated_as_new_versions(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db) as client:
        first = await client.put(INTAKE, json=_intake_body())
        assert first.status_code in (200, 201), first.text
        second = await client.put(INTAKE, json=_intake_body())
        assert second.status_code == 200, second.text
        read = await client.get(INTAKE)
    assert read.status_code == 200
    assert read.json()["version_no"] == 2


async def test_intake_settings_of_an_unknown_customer_type_are_404(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db) as client:
        response = await client.put(
            "/configurator/settings/intake/no_such_type", json=_intake_body()
        )
    assert response.status_code == 404


async def test_an_unknown_data_field_is_refused(db: AsyncConnection) -> None:  # noqa: F811
    body = _intake_body()
    body["steps"][0]["questions"][0]["field_key"] = "not_a_field"
    async with build_client(db) as client:
        response = await client.put(INTAKE, json=body)
    assert response.status_code == 422


async def test_an_unknown_document_type_is_refused(db: AsyncConnection) -> None:  # noqa: F811
    body = _intake_body()
    body["steps"][1]["documents"][0]["document_type"] = "not_a_document"
    async with build_client(db) as client:
        response = await client.put(INTAKE, json=body)
    assert response.status_code == 422


async def test_upload_settings_default_then_follow_a_save(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db) as client:
        saved = await client.put(
            UPLOAD,
            json={
                "max_file_bytes": 2_000_000,
                "allowed_content_types": ["application/pdf"],
            },
        )
        assert saved.status_code in (200, 201), saved.text
        read = await client.get(UPLOAD)
    assert read.json()["max_file_bytes"] == 2_000_000
    assert read.json()["allowed_content_types"] == ["application/pdf"]


async def test_a_person_without_the_admin_permission_cannot_change_settings(
    db: AsyncConnection,  # noqa: F811
) -> None:
    """AC4."""
    async with build_client(db, permissions=frozenset()) as client:
        assert (await client.put(INTAKE, json=_intake_body())).status_code == 403
        assert (await client.put(UPLOAD, json={})).status_code == 403
