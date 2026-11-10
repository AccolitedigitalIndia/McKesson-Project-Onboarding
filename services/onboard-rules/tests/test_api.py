"""API tests: CRUD, workflow, versions, audit, validation, health."""

from typing import Any

from fastapi.testclient import TestClient

from .conftest import AUTHOR, OTHER_AUTHOR, REVIEWER
from .rule_samples import rule_text


def create(client: TestClient, rule_id: str = "test-path", headers: dict[str, str] = AUTHOR) -> Any:
    return client.post("/rules", json={"content": rule_text(rule_id)}, headers=headers)


def submit(client: TestClient, rule_id: str = "test-path", headers: dict[str, str] = AUTHOR) -> Any:
    return client.post(
        f"/rules/{rule_id}/submit", json={"reason": "lower threshold"}, headers=headers
    )


def approve(client: TestClient, rule_id: str = "test-path", day: str = "2026-12-01") -> Any:
    return client.post(
        f"/rules/{rule_id}/approve", json={"effective_date": day, "comment": "ok"}, headers=REVIEWER
    )


# ---- health ----


def test_health(client: TestClient) -> None:
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "version": "0.1.0", "database": "ok"}


def test_catalog(client: TestClient) -> None:
    body = client.get("/catalog").json()
    names = {f["name"] for f in body["facts"]}
    assert "annual_spend" in names and "health_system" in names
    assert any(o["name"] == "path" for o in body["outcomes"])


# ---- CRUD ----


def test_create_get_list(client: TestClient) -> None:
    r = create(client)
    assert r.status_code == 201
    body = r.json()
    assert body["rule"]["status"] == "draft"
    assert body["rule"]["current_version"] is None
    assert body["validation"]["valid"] is True

    assert client.get("/rules/test-path").json()["has_draft"] is True
    page = client.get("/rules").json()
    assert page["total"] == 1 and page["items"][0]["id"] == "test-path"


def test_create_requires_actor_header(client: TestClient) -> None:
    r = client.post("/rules", json={"content": rule_text()})
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "unauthorized"


def test_create_rejects_unreadable_file_with_issues(client: TestClient) -> None:
    r = client.post("/rules", json={"content": "nonsense"}, headers=AUTHOR)
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "validation_failed" and err["issues"][0]["category"] == "syntax"


def test_create_duplicate_is_conflict(client: TestClient) -> None:
    create(client)
    assert create(client).status_code == 409


def test_list_pagination_filter_and_search(client: TestClient) -> None:
    for i in range(3):
        create(client, f"rule-{i}")
    page = client.get("/rules", params={"page": 2, "page_size": 2}).json()
    assert page["total"] == 3 and len(page["items"]) == 1 and page["page"] == 2
    assert client.get("/rules", params={"status": "approved"}).json()["total"] == 0
    assert client.get("/rules", params={"q": "rule-1"}).json()["total"] == 1
    assert client.get("/rules", params={"status": "bogus"}).status_code == 422


def test_get_missing_is_404(client: TestClient) -> None:
    assert client.get("/rules/nope").status_code == 404


def test_update_draft_and_id_must_match(client: TestClient) -> None:
    create(client)
    ok = client.put(
        "/rules/test-path",
        json={"content": rule_text(threshold="$15,000,000"), "note": "asked to lower"},
        headers=AUTHOR,
    )
    assert ok.status_code == 200 and "$15,000,000" in ok.json()["rule"]["content"]
    bad = client.put("/rules/test-path", json={"content": rule_text("other-id")}, headers=AUTHOR)
    assert bad.status_code == 422


def test_only_the_author_can_change_a_draft(client: TestClient) -> None:
    create(client)
    r = client.put("/rules/test-path", json={"content": rule_text()}, headers=OTHER_AUTHOR)
    assert r.status_code == 403


def test_delete_new_draft_removes_rule_but_keeps_audit(client: TestClient) -> None:
    create(client)
    r = client.delete("/rules/test-path", headers=AUTHOR)
    assert r.json()["result"] == "deleted"
    assert client.get("/rules/test-path").status_code == 404
    actions = [a["action"] for a in client.get("/rules/test-path/audit").json()]
    assert actions == ["created", "draft_deleted"]


# ---- workflow ----


def test_full_approval_flow_creates_immutable_version(client: TestClient) -> None:
    create(client)
    assert submit(client).json()["status"] == "submitted"
    r = approve(client)
    assert r.status_code == 200
    rule = r.json()
    assert rule["status"] == "approved" and rule["current_version"] == 1
    assert rule["has_draft"] is False
    assert "version: 1" in rule["content"] and "effective: 2026-12-01" in rule["content"]

    versions = client.get("/rules/test-path/versions").json()
    assert len(versions) == 1
    assert versions[0]["created_by"] == "alex" and versions[0]["approved_by"] == "riley"
    # approved rules cannot be deleted
    assert client.delete("/rules/test-path", headers=AUTHOR).status_code == 409


def test_second_revision_gets_version_2_and_discard_restores_approved(client: TestClient) -> None:
    create(client)
    submit(client)
    approve(client)
    r = client.put(
        "/rules/test-path", json={"content": rule_text(threshold="$15,000,000")}, headers=AUTHOR
    )
    assert r.json()["rule"]["status"] == "draft"
    assert r.json()["rule"]["current_version"] == 1

    d = client.delete("/rules/test-path", headers=AUTHOR).json()
    assert d["result"] == "draft_discarded"
    back = client.get("/rules/test-path").json()
    assert back["status"] == "approved" and "$20,000,000" in back["content"]

    client.put(
        "/rules/test-path", json={"content": rule_text(threshold="$15,000,000")}, headers=AUTHOR
    )
    submit(client)
    assert approve(client, day="2027-01-01").json()["current_version"] == 2
    assert [v["version_num"] for v in client.get("/rules/test-path/versions").json()] == [2, 1]


def test_reject_then_edit_and_resubmit(client: TestClient) -> None:
    create(client)
    submit(client)
    r = client.post(
        "/rules/test-path/reject", json={"reason": "threshold unclear"}, headers=REVIEWER
    )
    assert r.json()["status"] == "rejected"
    assert r.json()["review_comment"] == "threshold unclear"
    assert submit(client).status_code == 409  # must edit first
    client.put("/rules/test-path", json={"content": rule_text()}, headers=AUTHOR)
    assert submit(client).status_code == 200


def test_reviewer_role_and_separation_of_duties(client: TestClient) -> None:
    create(client)
    submit(client)
    r = client.post(
        "/rules/test-path/approve", json={"effective_date": "2026-12-01"}, headers=AUTHOR
    )
    assert r.status_code == 403
    own = {"X-Actor": "alex", "X-Actor-Role": "reviewer"}
    r = client.post("/rules/test-path/approve", json={"effective_date": "2026-12-01"}, headers=own)
    assert r.status_code == 403 and "own change" in r.json()["error"]["message"]


def test_submitted_rule_cannot_be_edited_or_resubmitted(client: TestClient) -> None:
    create(client)
    submit(client)
    assert (
        client.put("/rules/test-path", json={"content": rule_text()}, headers=AUTHOR).status_code
        == 409
    )
    assert submit(client).status_code == 409


def test_submit_blocked_by_validation_errors(client: TestClient) -> None:
    create(client)
    broken = rule_text().replace(
        "uses: [health_system, annual_spend]", "uses: [health_system, annual_spend, made_up_fact]"
    )
    client.put("/rules/test-path", json={"content": broken}, headers=AUTHOR)
    r = submit(client)
    assert r.status_code == 422
    assert any(
        "'made_up_fact' in uses is not in the fact catalog" in i["message"]
        for i in r.json()["error"]["issues"]
    )


def test_approve_needs_a_submitted_rule(client: TestClient) -> None:
    create(client)
    assert approve(client).status_code == 409


# ---- audit ----


def test_audit_trail_records_who_what_when(client: TestClient) -> None:
    create(client)
    submit(client)
    approve(client)
    trail = client.get("/rules/test-path/audit").json()
    assert [(a["action"], a["actor"]) for a in trail] == [
        ("created", "alex"),
        ("submitted", "alex"),
        ("approved", "riley"),
    ]
    assert trail[1]["details"]["reason"] == "lower threshold"
    assert trail[2]["details"]["version"] == 1 and trail[0]["timestamp"]


def test_audit_unknown_rule_is_404(client: TestClient) -> None:
    assert client.get("/rules/nope/audit").status_code == 404


# ---- validation endpoints ----


def test_validate_endpoints(client: TestClient) -> None:
    body = {"content": rule_text()}
    full = client.post("/rules/validate", json=body).json()
    assert full["valid"] is True and set(full["checks_run"]) == {
        "syntax",
        "completeness",
        "conflicts",
        "quality",
    }
    for kind in ("syntax", "conflicts", "completeness", "quality"):
        r = client.post(f"/rules/validate/{kind}", json=body)
        assert r.status_code == 200 and r.json()["checks_run"] == [kind]


def test_validate_reports_problems_in_plain_language(client: TestClient) -> None:
    r = client.post("/rules/validate/syntax", json={"content": "oops"}).json()
    assert r["valid"] is False and r["errors"][0]["category"] == "syntax"
    assert r["checks_run"] == ["syntax"]


def test_validate_conflicts_sees_other_rules(client: TestClient) -> None:
    create(client, "first-path")
    r = client.post("/rules/validate/conflicts", json={"content": rule_text("second-path")}).json()
    assert any(
        "'first-path'" in w["message"] and "may be redundant" in w["message"] for w in r["warnings"]
    )
    # editing the same rule is not compared with itself
    same = client.post(
        "/rules/validate/conflicts",
        json={"content": rule_text("first-path"), "rule_id": "first-path"},
    ).json()
    assert same["warnings"] == []


# ---- a rule written the way the plugin skill tells Claude to write one ----

SKILL_STYLE_RULE = """---
id: license-copy
name: License copy for Ohio customers
kind: data requirement
owner: Compliance
version: 1
uses: [license_state]
produces: [license_copy_required]
---

## What It Does

Asks Ohio customers for a copy of their license.

## Rule

1. If license_state is Ohio, then set license_copy_required to yes.
2. Otherwise, set license_copy_required to no.

## Examples

| Example | License state | License copy required |
| --- | --- | --- |
| Ohio | Ohio | Yes |
| Texas | Texas | No |
| Florida | Florida | No |

## Notes

Sample data.
"""


def test_a_rule_in_the_skill_format_goes_through_the_whole_flow(client: TestClient) -> None:
    created = client.post("/rules", json={"content": SKILL_STYLE_RULE}, headers=AUTHOR)
    assert created.status_code in (200, 201), created.text
    validation = created.json()["validation"]
    assert validation["valid"] is True and validation["errors"] == []
    assert submit(client, "license-copy").status_code == 200
    approved = approve(client, "license-copy", "2026-12-01")
    assert approved.status_code == 200, approved.text
    stored = client.get("/rules/license-copy").json()
    assert stored["status"] == "approved" and stored["current_version"] == 1
    assert "\neffective: 2026-12-01\n" in stored["content"]
    assert client.get("/rules/license-copy/versions").json()[0]["effective_date"] == "2026-12-01"
