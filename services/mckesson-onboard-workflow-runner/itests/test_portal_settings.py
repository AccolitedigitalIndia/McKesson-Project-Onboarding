"""The intake and document rule routes (MK2-03-02): save a draft, publish it, read back, and the
refusals. Each test runs in a rolled-back savepoint, like the rest of the itests.

The rule of a document type is a draft until a different person publishes it. The Runner started
without sign-in (``test_ui_enabled``, no person named) may publish its own draft: it has one actor.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncConnection

from itests.helpers import (  # noqa: F401  (fixtures)
    build_client,
    db,
)

INTAKE = "/configurator/settings/intake/independent_pharmacy"
TYPES = "/configurator/settings/document-types"
RULE = f"{TYPES}/w_9/rule"
RULE_BODY = {"max_file_bytes": 2_000_000, "allowed_content_types": ["application/pdf"]}


def _intake_body() -> dict[str, Any]:
    return {
        "steps": [
            {
                "key": "business",
                "title": "Business details",
                "kind": "questions",
                "questions": [{"field_key": "legal_name", "required": True}],
            },
            {"key": "licences", "title": "Licences", "kind": "documents"},
        ]
    }


def _signed_out_client(db: AsyncConnection) -> Any:  # noqa: F811
    """The local Runner: no person is named, so it publishes as the system."""
    return build_client(db, actor=None, test_ui_enabled=True)


# ------------------------------------------------------------------------------------ intake
async def test_intake_pages_are_saved_then_replaced_as_a_new_version(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db) as client:
        first = await client.put(INTAKE, json=_intake_body())
        assert first.status_code == 200, first.text
        assert first.json()["created"] is True
        second = await client.put(INTAKE, json=_intake_body())
        assert second.status_code == 200, second.text
        read = await client.get(INTAKE)
    body = read.json()
    assert body["version_no"] == 2
    assert [s["key"] for s in body["steps"]] == ["business", "licences"]
    assert body["steps"][0]["questions"][0]["field_key"] == "legal_name"
    assert body["steps"][0]["questions"][0]["required"] is True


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


# -------------------------------------------------------------------------- document rules
async def test_a_draft_applies_to_nothing_until_it_is_published(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db) as client:
        saved = await client.put(RULE, json=RULE_BODY)
        assert saved.status_code == 200, saved.text
        assert saved.json()["status"] == "draft"
        published = (await client.get(TYPES)).json()["document_types"]
    assert "w_9" not in [t["document_type"] for t in published] or all(
        t["max_file_bytes"] != 2_000_000 for t in published if t["document_type"] == "w_9"
    )


async def test_a_different_person_publishes_the_draft(db: AsyncConnection) -> None:  # noqa: F811
    async with build_client(db) as client:
        saved = await client.put(RULE, json=RULE_BODY)
        version = saved.json()["version_no"]
    async with _signed_out_client(db) as publisher:
        done = await publisher.post(f"{RULE}/{version}/publish")
        assert done.status_code == 200, done.text
        rules = (await publisher.get(TYPES)).json()["document_types"]
    w9 = next(t for t in rules if t["document_type"] == "w_9")
    assert w9["max_file_bytes"] == 2_000_000
    assert w9["allowed_content_types"] == ["application/pdf"]
    assert w9["allowed_extensions"] == [".pdf"]


async def test_the_person_who_saved_the_draft_cannot_publish_it(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db) as client:
        version = (await client.put(RULE, json=RULE_BODY)).json()["version_no"]
        refused = await client.post(f"{RULE}/{version}/publish")
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "same_approver"


async def test_the_last_person_to_edit_the_draft_cannot_publish_it(
    db: AsyncConnection,  # noqa: F811
) -> None:
    """A saves a draft, B changes it, B publishes: B would approve their own content. Refused;
    a third person may publish it."""
    editor = "00000000-0000-0000-0002-000000000102"  # seeded test users (itests/db/006)
    third = "00000000-0000-0000-0002-000000000101"
    permitted = frozenset({editor, third})
    async with build_client(db) as author:
        version = (await author.put(RULE, json=RULE_BODY)).json()["version_no"]
    changed = {"max_file_bytes": 3_000_000, "allowed_content_types": ["application/pdf"]}
    async with build_client(db, actor=editor, also_permitted=permitted) as b:
        edited = await b.put(RULE, json=changed)
        assert edited.status_code == 200, edited.text
        assert edited.json()["version_no"] == version  # the same draft, changed in place
        refused = await b.post(f"{RULE}/{version}/publish")
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "same_approver"
    async with build_client(db, actor=third, also_permitted=permitted) as c:
        done = await c.post(f"{RULE}/{version}/publish")
    assert done.status_code == 200, done.text


async def test_publishing_retires_the_version_published_before(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db) as author, _signed_out_client(db) as publisher:
        first = (await author.put(RULE, json=RULE_BODY)).json()["version_no"]
        await publisher.post(f"{RULE}/{first}/publish")
        newer = {
            "max_file_bytes": 500_000,
            "allowed_content_types": ["application/pdf", "image/png"],
        }
        second = (await author.put(RULE, json=newer)).json()["version_no"]
        assert second == first + 1
        await publisher.post(f"{RULE}/{second}/publish")
        versions = (await author.get(f"{TYPES}/w_9")).json()["versions"]
    by_no = {v["version_no"]: v for v in versions}
    assert by_no[second]["status"] == "published"
    assert by_no[first]["status"] == "retired"
    assert by_no[second]["max_file_bytes"] == 500_000
    assert versions[0]["version_no"] == second  # newest first


async def test_saving_again_changes_the_open_draft_it_does_not_add_another(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db) as client:
        first = (await client.put(RULE, json=RULE_BODY)).json()["version_no"]
        again = (await client.put(RULE, json={**RULE_BODY, "max_file_bytes": 3_000_000})).json()
        versions = (await client.get(f"{TYPES}/w_9")).json()["versions"]
    assert again["version_no"] == first
    drafts = [v for v in versions if v["status"] == "draft"]
    assert len(drafts) == 1 and drafts[0]["max_file_bytes"] == 3_000_000


async def test_a_version_that_is_not_a_draft_cannot_be_published_again(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db) as author, _signed_out_client(db) as publisher:
        version = (await author.put(RULE, json=RULE_BODY)).json()["version_no"]
        assert (await publisher.post(f"{RULE}/{version}/publish")).status_code == 200
        again = await publisher.post(f"{RULE}/{version}/publish")
    assert again.status_code == 409
    assert again.json()["error"]["code"] == "rule_not_draft"


async def test_an_unknown_document_type_or_version_is_404(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with _signed_out_client(db) as client:
        assert (await client.put(f"{TYPES}/no_such_type/rule", json=RULE_BODY)).status_code == 404
        assert (await client.get(f"{TYPES}/no_such_type")).status_code == 404
        assert (await client.post(f"{RULE}/999/publish")).status_code == 404


async def test_a_rule_that_cannot_be_enforced_is_refused(
    db: AsyncConnection,  # noqa: F811
) -> None:
    async with build_client(db) as client:
        for body in (
            {"max_file_bytes": 0, "allowed_content_types": ["application/pdf"]},
            {"max_file_bytes": 1000, "allowed_content_types": []},
            {"max_file_bytes": 1000, "allowed_content_types": ["application/zip"]},
        ):
            assert (await client.put(RULE, json=body)).status_code == 422


async def test_a_person_without_the_admin_permission_cannot_change_settings(
    db: AsyncConnection,  # noqa: F811
) -> None:
    """AC4."""
    async with build_client(db, permissions=frozenset()) as client:
        assert (await client.put(INTAKE, json=_intake_body())).status_code == 403
        assert (await client.put(RULE, json=RULE_BODY)).status_code == 403
        assert (await client.post(f"{RULE}/1/publish")).status_code == 403
