"""The onboarding settings API on a real PostgreSQL (MPL-1081 / MPL-1082): read, write, history, the
freeze hold, the refusals, the unversioned settings, and who may call."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
import pytest_asyncio
from mckesson_db import normalize_url
from shared_api.onboarding_settings import defaults
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.main import create_app
from testing.helpers import SERVICE_HEADERS, TEST_SERVICE_TOKENS, AsTheRouteCaller, make_settings

BASE = "/onboarding-settings"
# Seeded users (the runner's insert scripts): the portal admin holds configurator.access, the
# onboarding specialist does not; the dev approver is a second person.
ADMIN = "00000000-0000-0000-0002-000000000109"
SPECIALIST = "00000000-0000-0000-0002-000000000101"
SECOND = "00000000-0000-0000-0002-000000000001"
BEFORE_FREEZE = datetime(2027, 2, 2, 23, 59, 59, tzinfo=UTC)
FROM_FREEZE = datetime(2027, 2, 3, 0, 0, 0, tzinfo=UTC)
TEST_KEY = "itest_"


def acting(uid: str) -> dict[str, str]:
    return {"x-actor-uid": uid}


async def grant_everyone(session: Any, uid: uuid.UUID) -> frozenset[str]:
    return frozenset({"configurator.access"})


class Api:
    """The app, an HTTP client on it, and the clock the freeze is read against."""

    def __init__(self, client: httpx.AsyncClient, app: Any) -> None:
        self.client = client
        self.app = app

    def at(self, moment: datetime) -> None:
        self.app.state.clock = lambda: moment

    async def call(self, method: str, path: str, *, who: str = ADMIN, **kw: Any) -> httpx.Response:
        headers = {**acting(who), **kw.pop("headers", {})}
        return await self.client.request(method, BASE + path, headers=headers, **kw)

    async def put(self, doc: dict[str, Any], **kw: Any) -> httpx.Response:
        return await self.call("PUT", "", json=doc, **kw)

    async def patch(self, doc: dict[str, Any], **kw: Any) -> httpx.Response:
        return await self.call("PATCH", "", json=doc, **kw)


@pytest_asyncio.fixture
async def engine(seeded_database: str) -> AsyncIterator[Any]:
    eng = create_async_engine(normalize_url(seeded_database))
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture(autouse=True)
async def clean_settings(engine: Any) -> AsyncIterator[None]:
    """Settings are global: every test starts (and leaves them) as migrated."""
    await _reset(engine)
    yield
    await _reset(engine)


async def _reset(engine: Any) -> None:
    async with engine.begin() as conn:
        await conn.execute(text("DELETE FROM config.onboarding_settings WHERE version_no > 1"))
        await conn.execute(
            text(
                "UPDATE config.onboarding_settings SET status = 'current', is_current = true, "
                "decided_by = NULL, decided_at = NULL, hold_reason = NULL, decision_reason = NULL, "
                "settings = CAST(:d AS jsonb) WHERE version_no = 1"
            ),
            {"d": json.dumps(defaults().model_dump(mode="json"))},
        )
        await conn.execute(
            text(
                "UPDATE config.config_parameter SET value_text = '2027-02-03' "
                "WHERE param_key = 'onboarding_settings_freeze_from'"
            )
        )
        await conn.execute(text("DELETE FROM config.reason_code WHERE code_key LIKE 'itest_%'"))
        await conn.execute(
            text("UPDATE config.data_field SET label = 'Legal name' WHERE field_key = 'legal_name'")
        )
        await conn.execute(
            text(
                "UPDATE config.data_field SET lockable = false, inherit = true "
                "WHERE field_key = 'legal_name'"
            )
        )
        await conn.execute(
            text(
                "DELETE FROM config.config_change_log WHERE table_name IN "
                "('onboarding_settings', 'reason_code', 'data_field')"
            )
        )


@pytest_asyncio.fixture
async def api(seeded_database: str) -> AsyncIterator[Api]:
    """The app with every actor holding ``configurator.access`` (the permission itself has its own
    test) and the clock before the freeze."""
    app = create_app(make_settings(seeded_database))
    async with app.router.lifespan_context(app):
        app.state.permission_loader = grant_everyone
        app.state.clock = lambda: BEFORE_FREEZE
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test", auth=AsTheRouteCaller(app)
        ) as c:
            yield Api(c, app)


def doc(**sections: Any) -> dict[str, Any]:
    """The default document with sections replaced."""
    return {**defaults().model_dump(mode="json"), **sections}


async def scalar(engine: Any, sql: str, **p: Any) -> Any:
    async with engine.connect() as conn:
        return (await conn.execute(text(sql), p)).scalar_one()


# ------------------------------------------------------------------ reading
async def test_the_runner_reads_the_current_settings(api: Api) -> None:
    r = await api.client.get(f"{BASE}/current")  # the runner's key, no actor
    assert r.status_code == 200, r.text
    assert r.json() == {"version_no": 1, "settings": defaults().model_dump(mode="json")}


async def test_one_read_returns_everything_step_1_can_change(api: Api) -> None:
    r = await api.call("GET", "")
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["version_no"], body["state"]) == (1, "current")
    assert body["settings"]["lookups"]["dnb"]["enabled"] is False
    assert (body["freeze_from"], body["frozen"], body["held"]) == ("2027-02-03", False, [])
    reasons = {(x["scope"], x["code_key"]) for x in body["rejection_reasons"]}
    assert ("hold", "awaiting_customer") in reasons
    fields = {f["field_key"] for f in body["core_data_fields"]}
    assert fields == {
        "legal_name",
        "address",
        "primary_contact_email",
        "specialty",
        "location_count",
    }
    versions = {w["customer_type"]: w for w in body["workflow_versions"]}
    assert versions["gpo"]["workflow_key"] and versions["gpo"]["version_no"] >= 1


# ------------------------------------------------------------------ writing and history
async def test_a_put_makes_the_next_version_live_and_the_history_shows_it(api: Api) -> None:
    r = await api.put(doc(required_fields=["legal_name", "address", "specialty"]))
    assert r.status_code == 201, r.text
    assert r.json() == {
        "state": "applied",
        "version_no": 2,
        "unchanged": False,
        "hold_reason": None,
        "changed_sections": ["required_fields"],
    }
    current = (await api.client.get(f"{BASE}/current")).json()
    assert current["version_no"] == 2
    assert current["settings"]["required_fields"] == ["legal_name", "address", "specialty"]

    history = (await api.call("GET", "/history?include=log")).json()
    assert [(v["version_no"], v["status"]) for v in history["versions"]] == [
        (2, "current"),
        (1, "superseded"),
    ]
    assert history["versions"][0]["changed_sections"] == ["required_fields"]
    assert history["versions"][0]["created_by"] == ADMIN
    actions = [(e["table_name"], e["action"]) for e in history["log"]]
    assert ("onboarding_settings", "insert") in actions and (
        "onboarding_settings",
        "update",
    ) in actions
    one = (await api.call("GET", "/versions/1")).json()
    assert one["status"] == "superseded" and one["settings"] == defaults().model_dump(mode="json")
    assert (await api.call("GET", "/versions/99")).status_code == 404


async def test_history_is_paged(api: Api) -> None:
    for fields in (["legal_name"], ["legal_name", "specialty"], ["legal_name", "address"]):
        assert (await api.put(doc(required_fields=fields))).status_code == 201
    page = (await api.call("GET", "/history?limit=2&offset=1")).json()
    assert [v["version_no"] for v in page["versions"]] == [3, 2]
    assert (page["limit"], page["offset"]) == (2, 1)
    assert (await api.call("GET", "/history?limit=101")).status_code == 422


async def test_the_same_document_again_makes_no_version(api: Api) -> None:
    r = await api.put(doc())
    assert r.status_code == 200, r.text
    assert (r.json()["state"], r.json()["unchanged"], r.json()["version_no"]) == (
        "unchanged",
        True,
        1,
    )
    versions = (await api.call("GET", "/history")).json()["versions"]
    assert [v["version_no"] for v in versions] == [1]


async def test_a_patch_changes_the_sections_it_names(api: Api) -> None:
    r = await api.patch({"lookups": {"dnb": {"enabled": True, "timeout_seconds": 30}}})
    assert r.status_code == 201, r.text
    assert r.json()["changed_sections"] == ["lookups"]
    settings = (await api.client.get(f"{BASE}/current")).json()["settings"]
    assert settings["lookups"]["dnb"]["enabled"] is True
    assert settings["lookups"]["dnb"]["timeout_seconds"] == 30
    assert settings["lookups"]["npi"] == defaults().lookups["npi"].model_dump(mode="json")
    assert settings["required_fields"] == defaults().required_fields
    # an empty patch changes nothing
    again = await api.patch({})
    assert (again.status_code, again.json()["state"]) == (200, "unchanged")


async def test_each_setting_can_be_read_written_and_changed(api: Api) -> None:
    """The ticket's test: every setting of the document, one save each."""
    await api.patch({"required_fields": ["legal_name", "specialty"]})
    await api.patch({"lookups": {"hibcc": {"enabled": False}}})
    await api.patch({"lookups": {"lexisnexis": {"timeout_seconds": 45, "max_attempts": 3}}})
    await api.patch({"notification_mappings": {"welcome": "outstanding_items"}})
    current = (await api.client.get(f"{BASE}/current")).json()
    s = current["settings"]
    assert current["version_no"] == 5
    assert s["required_fields"] == ["legal_name", "specialty"]
    assert s["lookups"]["hibcc"]["enabled"] is False
    assert (
        s["lookups"]["lexisnexis"]["timeout_seconds"],
        s["lookups"]["lexisnexis"]["max_attempts"],
    ) == (45, 3)
    assert s["notification_mappings"] == {"welcome": "outstanding_items"}
    sections = [
        v["changed_sections"] for v in (await api.call("GET", "/history")).json()["versions"]
    ]
    assert sections == [
        ["notification_mappings"],
        ["lookups"],
        ["lookups"],
        ["required_fields"],
        [],
    ]


async def test_writes_are_attributed_to_the_person_acting(api: Api, engine: Any) -> None:
    assert (await api.put(doc(required_fields=["legal_name"]), who=SECOND)).status_code == 201
    assert (
        str(
            await scalar(
                engine, "SELECT created_by FROM config.onboarding_settings WHERE version_no = 2"
            )
        )
        == SECOND
    )
    assert (
        str(
            await scalar(
                engine,
                "SELECT created_by FROM config.config_change_log "
                "WHERE table_name = 'onboarding_settings' AND action = 'insert' "
                "ORDER BY created_at DESC LIMIT 1",
            )
        )
        == SECOND
    )


# ------------------------------------------------------------------ refusals
async def test_an_intake_only_field_cannot_be_required(api: Api) -> None:
    r = await api.put(doc(required_fields=["legal_name", "dea_number"]))
    assert r.status_code == 422, r.text
    assert r.json()["code"] == "intake_only_field"
    assert "dea_number" in r.json()["message"]
    assert (await api.client.get(f"{BASE}/current")).json()["version_no"] == 1


async def test_an_unknown_field_cannot_be_required(api: Api) -> None:
    r = await api.patch({"required_fields": ["legal_name", "no_such_field"]})
    assert (r.status_code, r.json()["code"]) == (422, "unknown_field")
    assert "no_such_field" in r.json()["message"]


async def test_the_release_check_cannot_be_removed(api: Api) -> None:
    for sections in (
        {"sales_release_required": False, "contact_email_check": True},
        {"sales_release_required": True, "contact_email_check": False},
    ):
        for save in (api.put(doc(release_check=sections)), api.patch({"release_check": sections})):
            r = await save
            assert (r.status_code, r.json()["code"]) == (422, "release_check_required")
    assert (await api.client.get(f"{BASE}/current")).json()["version_no"] == 1


async def test_a_notification_mapping_needs_an_existing_template(api: Api) -> None:
    r = await api.patch({"notification_mappings": {"welcome": "no_such_template"}})
    assert (r.status_code, r.json()["code"]) == (422, "unknown_template")
    ok = await api.patch({"notification_mappings": {"welcome": "hin_call_expected"}})
    assert ok.status_code == 201


async def test_a_lookup_that_can_outlast_the_send_budget_is_refused(api: Api) -> None:
    slow = {"timeout_seconds": 120, "max_attempts": 2}
    r = await api.patch({"lookups": {"npi": slow}})
    assert (r.status_code, r.json()["code"]) == (422, "lookup_exceeds_send_budget")
    assert "npi" in r.json()["message"]
    # a source that is off is not called, so it may hold any numbers in range
    off = await api.patch({"lookups": {"dnb": {**slow, "enabled": False}}})
    assert off.status_code == 201, off.text


async def test_a_malformed_document_is_a_validation_error_naming_fields_only(api: Api) -> None:
    bad = [
        doc(required_fields=[]),
        doc(required_fields=["Legal Name"]),
        doc(lookups={"npi": {"enabled": True}}),
        doc(surprise=True),
    ]
    for payload in bad:
        r = await api.put(payload)
        assert (r.status_code, r.json()["code"]) == (422, "validation_error"), payload
    r = await api.patch({"lookups": {"npi": {"timeout_seconds": 0}}})
    assert (r.status_code, r.json()["code"]) == (422, "validation_error")
    assert "0" not in r.json()["message"].replace("lookups", "")  # no value is echoed back


# ------------------------------------------------------------------ the freeze
async def test_after_the_freeze_a_save_is_held_and_changes_nothing(api: Api) -> None:
    api.at(FROM_FREEZE)
    r = await api.put(doc(required_fields=["legal_name", "specialty"]), who=ADMIN)
    assert r.status_code == 202, r.text
    assert (r.json()["state"], r.json()["version_no"], r.json()["hold_reason"]) == (
        "held",
        2,
        "after_freeze",
    )
    current = (await api.client.get(f"{BASE}/current")).json()
    assert (current["version_no"], current["settings"]["required_fields"]) == (
        1,
        defaults().required_fields,
    )
    overview = (await api.call("GET", "")).json()
    assert overview["frozen"] is True
    assert [(h["version_no"], h["changed_sections"]) for h in overview["held"]] == [
        (2, ["required_fields"])
    ]
    history = (await api.call("GET", "/history")).json()["versions"]
    assert [(v["version_no"], v["status"]) for v in history] == [(2, "held"), (1, "current")]


async def test_the_freeze_starts_at_the_first_instant_of_its_day(api: Api) -> None:
    api.at(BEFORE_FREEZE)
    assert (await api.put(doc(required_fields=["legal_name"]))).status_code == 201
    api.at(FROM_FREEZE)
    assert (await api.put(doc(required_fields=["legal_name", "specialty"]))).status_code == 202


async def test_a_held_version_is_released_by_a_different_person(api: Api) -> None:
    api.at(FROM_FREEZE)
    assert (await api.put(doc(required_fields=["legal_name"]), who=ADMIN)).status_code == 202
    same = await api.call("POST", "/held/2/release", who=ADMIN)
    assert (same.status_code, same.json()["code"]) == (409, "same_person")
    assert (await api.client.get(f"{BASE}/current")).json()["version_no"] == 1

    released = await api.call("POST", "/held/2/release", who=SECOND)
    assert released.status_code == 200, released.text
    assert (released.json()["state"], released.json()["version_no"]) == ("applied", 2)
    current = (await api.client.get(f"{BASE}/current")).json()
    assert (current["version_no"], current["settings"]["required_fields"]) == (2, ["legal_name"])
    history = (await api.call("GET", "/history")).json()["versions"]
    assert [(v["version_no"], v["status"], v["decided_by"]) for v in history] == [
        (2, "current", SECOND),
        (1, "superseded", None),
    ]
    assert (await api.call("POST", "/held/2/release", who=SECOND)).json()["code"] == "not_held"


async def test_releasing_a_version_rejects_the_older_held_ones(api: Api) -> None:
    api.at(FROM_FREEZE)
    await api.put(doc(required_fields=["legal_name"]))
    await api.put(doc(required_fields=["legal_name", "specialty"]))
    await api.put(doc(required_fields=["legal_name", "address"]))
    assert (await api.call("POST", "/held/3/release", who=SECOND)).status_code == 200
    states = {
        v["version_no"]: (v["status"], v["decision_reason"])
        for v in (await api.call("GET", "/history")).json()["versions"]
    }
    assert states == {
        4: ("held", None),
        3: ("current", None),
        2: ("rejected", "superseded"),
        1: ("superseded", None),
    }


async def test_releasing_a_held_version_saved_before_another_release_is_refused(
    api: Api,
) -> None:
    api.at(FROM_FREEZE)
    await api.put(doc(required_fields=["legal_name"]))  # v2 held on v1
    await api.put(doc(required_fields=["legal_name", "specialty"]))  # v3 held on v1
    assert (await api.call("POST", "/held/2/release", who=SECOND)).status_code == 200
    stale = await api.call("POST", "/held/3/release", who=SECOND)  # a copy of v1: undoes v2
    assert (stale.status_code, stale.json()["code"]) == (409, "base_changed")
    current = (await api.call("GET", "/current")).json()
    assert (current["version_no"], current["settings"]["required_fields"]) == (2, ["legal_name"])
    assert (
        await api.call("POST", "/held/3/reject", who=SECOND, json={"reason": "stale"})
    ).status_code == 200


async def test_each_write_leaves_one_audit_record_with_the_person_acting(
    api: Api, engine: Any
) -> None:
    sql = (
        "SELECT count(*) FROM audit.audit_log WHERE entity_type = :t AND actor_uid = "
        "CAST(:a AS uuid)"
    )
    before = await scalar(engine, sql, t="onboarding_settings", a=SECOND)
    assert (await api.put(doc(required_fields=["legal_name"]), who=SECOND)).status_code == 201
    assert await scalar(engine, sql, t="onboarding_settings", a=SECOND) == before + 1
    row = await scalar(
        engine,
        "SELECT actor_service FROM audit.audit_log WHERE entity_type = 'onboarding_settings' "
        "AND actor_uid = CAST(:a AS uuid) ORDER BY occurred_at DESC LIMIT 1",
        a=SECOND,
    )
    assert row == "bff-internal"
    # a held save changes no current version but is still recorded (the held list changes)
    api.at(FROM_FREEZE)
    held = await scalar(engine, sql, t="onboarding_settings", a=SECOND)
    assert (
        await api.put(doc(required_fields=["legal_name", "specialty"]), who=SECOND)
    ).status_code == 202
    assert await scalar(engine, sql, t="onboarding_settings", a=SECOND) == held + 1
    # a refused write leaves none
    refused = await scalar(engine, sql, t="onboarding_settings", a=SECOND)
    assert (await api.put(doc(required_fields=["no_such_field_x"]), who=SECOND)).status_code == 422
    assert await scalar(engine, sql, t="onboarding_settings", a=SECOND) == refused


async def test_a_held_version_can_be_rejected_with_a_reason(api: Api) -> None:
    api.at(FROM_FREEZE)
    await api.put(doc(required_fields=["legal_name"]))
    missing = await api.call("POST", "/held/2/reject", who=SECOND, json={})
    assert (missing.status_code, missing.json()["code"]) == (422, "validation_error")
    r = await api.call("POST", "/held/2/reject", who=SECOND, json={"reason": "not agreed"})
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["decision_reason"], r.json()["decided_by"]) == (
        "rejected",
        "not agreed",
        SECOND,
    )
    assert (await api.client.get(f"{BASE}/current")).json()["version_no"] == 1
    again = await api.call("POST", "/held/2/reject", json={"reason": "x"})
    assert (again.status_code, again.json()["code"]) == (409, "not_held")
    current = await api.call("POST", "/held/1/reject", json={"reason": "x"})
    assert (current.status_code, current.json()["code"]) == (409, "not_held")
    assert (await api.call("POST", "/held/42/release", who=SECOND)).status_code == 404
    log = (await api.call("GET", "/history?include=log")).json()["log"]
    assert "not agreed" in [e["reason"] for e in log]


async def test_a_held_version_is_checked_again_when_released(api: Api, engine: Any) -> None:
    api.at(FROM_FREEZE)
    await api.patch({"notification_mappings": {"welcome": "hin_call_expected"}})
    async with engine.begin() as conn:  # the template is removed while the version waits
        await conn.execute(
            text(
                "UPDATE config.notification_template SET template_key = 'hin_call_expected_x' "
                "WHERE template_key = 'hin_call_expected'"
            )
        )
    try:
        r = await api.call("POST", "/held/2/release", who=SECOND)
        assert (r.status_code, r.json()["code"]) == (422, "unknown_template")
        assert (await api.client.get(f"{BASE}/current")).json()["version_no"] == 1
    finally:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE config.notification_template SET template_key = 'hin_call_expected' "
                    "WHERE template_key = 'hin_call_expected_x'"
                )
            )


async def test_an_unreadable_freeze_date_holds_the_save(api: Api, engine: Any) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE config.config_parameter SET value_text = 'soon' "
                "WHERE param_key = 'onboarding_settings_freeze_from'"
            )
        )
    r = await api.put(doc(required_fields=["legal_name"]))
    assert (r.status_code, r.json()["state"]) == (202, "held")


async def test_npi_cannot_be_required_because_the_start_event_carries_it_as_an_identifier(
    api: Api,
) -> None:
    r = await api.put(doc(required_fields=["legal_name", "npi"]))
    assert r.status_code == 422, r.text
    assert r.json()["code"] in {"intake_only_field", "unknown_field"}


async def test_a_put_must_send_every_section(api: Api) -> None:
    r = await api.call("PUT", "", json={"required_fields": ["legal_name"]})
    assert r.status_code == 422, r.text
    assert "lookups" in r.json()["message"]
    assert (await api.client.get(f"{BASE}/current")).json()["version_no"] == 1


async def test_a_patch_of_one_lookup_field_keeps_the_rest_of_that_source(api: Api) -> None:
    r = await api.patch({"lookups": {"dnb": {"timeout_seconds": 30}}})
    assert r.status_code == 201, r.text
    dnb = (await api.client.get(f"{BASE}/current")).json()["settings"]["lookups"]["dnb"]
    assert dnb["enabled"] is False  # still off: the patch did not name it
    assert dnb["timeout_seconds"] == 30


async def test_a_deleted_freeze_parameter_does_not_lift_the_freeze(api: Api, engine: Any) -> None:
    async with engine.begin() as conn:
        saved = (
            await conn.execute(
                text(
                    "DELETE FROM config.config_parameter "
                    "WHERE param_key = 'onboarding_settings_freeze_from' RETURNING value_text, unit"
                )
            )
        ).one()
    try:
        api.at(FROM_FREEZE)
        r = await api.put(doc(required_fields=["legal_name"]))
        assert (r.status_code, r.json()["state"]) == (202, "held")
    finally:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO config.config_parameter (created_by, updated_by, param_key, "
                    "config_scope, value_text, unit) VALUES "
                    "('ffffffff-ffff-ffff-ffff-ffffffffffff', "
                    "'ffffffff-ffff-ffff-ffff-ffffffffffff', 'onboarding_settings_freeze_from', "
                    "'foundation', :v, :u)"
                ),
                {"v": saved[0], "u": saved[1]},
            )


async def test_a_held_version_that_no_longer_parses_is_not_released_as_the_defaults(
    api: Api, engine: Any
) -> None:
    api.at(FROM_FREEZE)
    await api.patch({"required_fields": ["legal_name"]})
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "UPDATE config.onboarding_settings SET settings = '{\"bad\": 1}' WHERE version_no "
                "= 2"
            )
        )
    r = await api.call("POST", "/held/2/release", who=SECOND)
    assert (r.status_code, r.json()["code"]) == (422, "held_version_unreadable")
    assert (await api.client.get(f"{BASE}/current")).json()["version_no"] == 1


async def test_two_patches_of_different_sections_at_once_keep_both(api: Api) -> None:
    a, b = await asyncio.gather(
        api.patch({"required_fields": ["legal_name"]}),
        api.patch({"notification_mappings": {"welcome": "hin_call_expected"}}),
    )
    assert (a.status_code, b.status_code) == (201, 201), (a.text, b.text)
    current = (await api.client.get(f"{BASE}/current")).json()
    assert current["version_no"] == 3
    assert current["settings"]["required_fields"] == ["legal_name"]
    assert current["settings"]["notification_mappings"] == {"welcome": "hin_call_expected"}


async def test_the_database_refuses_the_author_releasing_their_own_version(engine: Any) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO config.onboarding_settings (created_by, updated_by, version_no, "
                "settings, "
                "status, is_current, hold_reason) VALUES (:a, :a, 9, '{}', 'held', false, 'x')"
            ),
            {"a": ADMIN},
        )
    with pytest.raises(Exception, match="onboarding_settings_decided_by_ck"):
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "UPDATE config.onboarding_settings SET status = 'superseded', is_current = "
                    "false "
                    "WHERE version_no = 1"
                )
            )
            await conn.execute(
                text(
                    "UPDATE config.onboarding_settings SET status = 'current', is_current = true, "
                    "decided_by = :a WHERE version_no = 9"
                ),
                {"a": ADMIN},
            )


# ------------------------------------------------------------------ concurrency
async def test_a_conditional_save_on_a_stale_version_is_a_conflict(api: Api) -> None:
    assert (await api.put(doc(required_fields=["legal_name"]))).status_code == 201
    stale = await api.put(
        doc(required_fields=["legal_name", "specialty"]), params={"base_version_no": 1}
    )
    assert (stale.status_code, stale.json()["code"]) == (409, "conflict")
    fresh = await api.patch(
        {"required_fields": ["legal_name", "specialty"]}, params={"base_version_no": 2}
    )
    assert fresh.status_code == 201


async def test_two_saves_at_once_with_the_same_base_one_wins_and_one_conflicts(api: Api) -> None:
    first, second = await asyncio.gather(
        api.put(doc(required_fields=["legal_name"]), params={"base_version_no": 1}, who=ADMIN),
        api.put(
            doc(required_fields=["legal_name", "specialty"]),
            params={"base_version_no": 1},
            who=SECOND,
        ),
    )
    assert sorted([first.status_code, second.status_code]) == [201, 409]
    versions = (await api.call("GET", "/history")).json()["versions"]
    assert [v["version_no"] for v in versions] == [2, 1]


async def test_two_unconditional_saves_at_once_are_both_kept_in_order(api: Api) -> None:
    a, b = await asyncio.gather(
        api.put(doc(required_fields=["legal_name"])),
        api.put(doc(required_fields=["legal_name", "specialty"])),
    )
    assert (a.status_code, b.status_code) == (201, 201)
    assert sorted([a.json()["version_no"], b.json()["version_no"]]) == [2, 3]
    statuses = [v["status"] for v in (await api.call("GET", "/history")).json()["versions"]]
    assert statuses == ["current", "superseded", "superseded"]  # exactly one is current


# ------------------------------------------------------------------ rejection reasons
async def test_rejection_reasons_are_read_added_and_renamed_with_a_log(api: Api) -> None:
    listed = (await api.call("GET", "/rejection-reasons")).json()
    assert {
        "scope": "hold",
        "code_key": "awaiting_customer",
        "name": "Waiting for the customer",
    } in listed
    added = await api.call(
        "POST",
        "/rejection-reasons",
        json={"scope": "cancel", "code_key": "itest_dupe", "name": "Duplicate"},
    )
    assert added.status_code == 201, added.text
    assert added.json() == {"scope": "cancel", "code_key": "itest_dupe", "name": "Duplicate"}
    dup = await api.call(
        "POST",
        "/rejection-reasons",
        json={"scope": "cancel", "code_key": "itest_dupe", "name": "Other"},
    )
    assert (dup.status_code, dup.json()["code"]) == (409, "already_exists")
    renamed = await api.call(
        "PATCH", "/rejection-reasons/cancel/itest_dupe", json={"name": "A duplicate"}
    )
    assert (renamed.status_code, renamed.json()["name"]) == (200, "A duplicate")
    gone = await api.call("PATCH", "/rejection-reasons/cancel/itest_nope", json={"name": "x"})
    assert (gone.status_code, gone.json()["code"]) == (404, "reason_not_found")
    assert (
        await api.call("PATCH", "/rejection-reasons/other/itest_dupe", json={"name": "x"})
    ).status_code == 422
    bad = await api.call(
        "POST", "/rejection-reasons", json={"scope": "cancel", "code_key": "Bad Key", "name": "x"}
    )
    assert bad.status_code == 422
    log = (await api.call("GET", "/history?include=log")).json()["log"]
    reason_log = [e for e in log if e["table_name"] == "reason_code"]
    assert [e["action"] for e in reason_log] == ["update", "insert"]
    assert reason_log[0]["old_values"] == {"name": "Duplicate"}
    assert reason_log[0]["new_values"] == {"name": "A duplicate"}
    assert reason_log[0]["created_by"] == ADMIN


# ------------------------------------------------------------------ core data fields
async def test_core_data_fields_change_label_lockable_and_inherit_only(
    api: Api, engine: Any
) -> None:
    listed = {f["field_key"]: f for f in (await api.call("GET", "/core-data-fields")).json()}
    assert listed["legal_name"]["lockable"] is False and listed["legal_name"]["inherit"] is True
    r = await api.call(
        "PATCH",
        "/core-data-fields/legal_name",
        json={"label": "Legal business name", "lockable": True, "inherit": False},
    )
    assert r.status_code == 200, r.text
    assert (r.json()["label"], r.json()["lockable"], r.json()["inherit"]) == (
        "Legal business name",
        True,
        False,
    )
    assert r.json()["data_type"] == "text" and r.json()["writer_role"] == "customer"
    for forbidden in (
        {"data_type": "json"},
        {"writer_role": "sales"},
        {"sensitivity": "public"},
        {"field_key": "x"},
    ):
        refused = await api.call("PATCH", "/core-data-fields/legal_name", json=forbidden)
        assert (refused.status_code, refused.json()["code"]) == (422, "validation_error")
    assert (
        await scalar(
            engine, "SELECT data_type FROM config.data_field WHERE field_key = 'legal_name'"
        )
        == "text"
    )
    not_core = await api.call("PATCH", "/core-data-fields/dea_number", json={"label": "DEA"})
    assert (not_core.status_code, not_core.json()["code"]) == (404, "field_not_found")
    log = [
        e
        for e in (await api.call("GET", "/history?include=log")).json()["log"]
        if e["table_name"] == "data_field"
    ]
    assert [e["action"] for e in log] == ["update"]
    assert log[0]["new_values"] == {
        "label": "Legal business name",
        "lockable": True,
        "inherit": False,
    }
    unchanged = await api.call("PATCH", "/core-data-fields/legal_name", json={"lockable": True})
    assert unchanged.status_code == 200


async def test_after_the_freeze_the_unversioned_settings_are_refused(api: Api) -> None:
    api.at(FROM_FREEZE)
    added = await api.call(
        "POST", "/rejection-reasons", json={"scope": "hold", "code_key": "itest_f", "name": "F"}
    )
    assert (added.status_code, added.json()["code"]) == (409, "frozen")
    renamed = await api.call(
        "PATCH", "/rejection-reasons/hold/awaiting_customer", json={"name": "x"}
    )
    assert (renamed.status_code, renamed.json()["code"]) == (409, "frozen")
    field = await api.call("PATCH", "/core-data-fields/legal_name", json={"label": "x"})
    assert (field.status_code, field.json()["code"]) == (409, "frozen")
    assert (await api.call("GET", "/rejection-reasons")).status_code == 200  # reading is fine


# ------------------------------------------------------------------ workflow versions
async def test_workflow_versions_are_read_only(api: Api) -> None:
    r = await api.call("GET", "/workflow-versions")
    assert r.status_code == 200, r.text
    by_type = {w["customer_type"]: w for w in r.json()}
    assert by_type["gpo"]["workflow_key"] and by_type["gpo"]["version_no"] >= 1
    for method in ("PUT", "PATCH", "POST", "DELETE"):
        assert (await api.call(method, "/workflow-versions", json={})).status_code == 405


# ------------------------------------------------------------------ who may call
ADMIN_ROUTES = [
    ("GET", ""),
    ("GET", "/history"),
    ("GET", "/versions/1"),
    ("PUT", ""),
    ("PATCH", ""),
    ("POST", "/held/2/release"),
    ("POST", "/held/2/reject"),
    ("GET", "/rejection-reasons"),
    ("POST", "/rejection-reasons"),
    ("PATCH", "/rejection-reasons/hold/awaiting_customer"),
    ("GET", "/core-data-fields"),
    ("PATCH", "/core-data-fields/legal_name"),
    ("GET", "/workflow-versions"),
]


async def test_every_settings_route_wants_a_key_and_the_right_service(api: Api) -> None:
    runner = SERVICE_HEADERS
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=api.app), base_url="http://test"
    ) as bare:
        for method, path in [*ADMIN_ROUTES, ("GET", "/current")]:
            url = BASE + path
            assert (await bare.request(method, url)).status_code == 401, url
            wrong = await bare.request(method, url, headers={"x-service-token": "w" * 30})
            assert wrong.status_code == 401, url
        for method, path in ADMIN_ROUTES:  # the runner's key opens none of the admin routes
            r = await bare.request(method, BASE + path, headers={**runner, **acting(ADMIN)})
            assert r.status_code == 403, path
            # the interceptor refusing a service key: not the person's code (bff-internal reads it)
            assert r.json()["detail"] == "Forbidden", path
        ok = await bare.request("GET", f"{BASE}/current", headers=runner)
        assert ok.status_code == 200
    staff = {"x-service-token": TEST_SERVICE_TOKENS["bff-internal"]}
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=api.app), base_url="http://test"
    ) as bare:
        assert (
            await bare.get(f"{BASE}/current", headers=staff)
        ).status_code == 200  # both may read
        denied = await bare.post(
            "/cases", headers=staff, json={}
        )  # the staff key opens no case route
        assert denied.status_code == 403


async def test_the_actor_is_required_and_must_be_a_user_id(api: Api) -> None:
    missing = await api.client.get(BASE)
    assert (missing.status_code, missing.json()["code"]) == (400, "actor_required")
    bad = await api.call("GET", "", who="not-a-uuid")
    assert (bad.status_code, bad.json()["code"]) == (400, "actor_invalid")


async def test_the_permission_is_read_from_the_database_for_the_person_acting(
    seeded_database: str, engine: Any
) -> None:
    # Roles carry no permission until an administrator maps one (migrations leave the mapping to
    # them): map configurator.access to portal.admin for this test, and take it away again.
    async with engine.begin() as conn:
        mapped = (
            await conn.execute(
                text(
                    "INSERT INTO onboard.auth_group_permission (group_uid, permission_uid) "
                    "SELECT g.uid, p.uid FROM onboard.auth_group g, onboard.auth_permission p "
                    "WHERE g.group_name = 'portal.admin' AND p.code = 'configurator.access' "
                    "ON CONFLICT (group_uid, permission_uid) DO NOTHING RETURNING uid"
                )
            )
        ).first()
    try:
        app = create_app(make_settings(seeded_database))  # the real permission loader
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://test",
                auth=AsTheRouteCaller(app),
            ) as c:
                admin = await c.get(BASE, headers=acting(ADMIN))
                assert admin.status_code == 200, admin.text
                for who in (SPECIALIST, str(uuid.uuid4())):  # no configurator role / no such user
                    denied = await c.get(BASE, headers=acting(who))
                    assert denied.status_code == 403, who
                    assert "error" in denied.json()  # the standard envelope with a reference
                    # the person's refusal says so: bff-internal tells it from a refused key by this
                    assert denied.json()["detail"] == "actor_not_permitted", who
                body = doc(required_fields=["legal_name"])
                written = await c.put(BASE, headers=acting(SPECIALIST), json=body)
                assert written.status_code == 403
                assert (await c.get(f"{BASE}/current")).json()["version_no"] == 1
    finally:
        if mapped is not None:
            async with engine.begin() as conn:
                await conn.execute(
                    text("DELETE FROM onboard.auth_group_permission WHERE uid = :u"),
                    {"u": mapped[0]},
                )


async def test_a_permission_store_failure_is_a_503_never_an_allow(api: Api) -> None:
    async def broken(session: Any, uid: uuid.UUID) -> frozenset[str]:
        raise RuntimeError("store down")

    api.app.state.permission_loader = broken
    r = await api.put(doc(required_fields=["legal_name"]))
    assert (r.status_code, r.json()["code"]) == (503, "permission_lookup_failed")
    assert (await api.client.get(f"{BASE}/current")).json()["version_no"] == 1


async def test_the_events_log_ids_and_names_but_no_values(
    api: Api, logs: list[dict[str, Any]]
) -> None:
    await api.put(doc(required_fields=["legal_name", "specialty"]))
    api.at(FROM_FREEZE)
    await api.put(doc(required_fields=["legal_name"]))
    await api.call("POST", "/held/3/release", who=SECOND)
    events = {e["event"]: e for e in logs}
    assert {
        "onboarding_settings_applied",
        "onboarding_settings_held",
        "onboarding_settings_released",
    } <= set(events)
    applied = events["onboarding_settings_applied"]
    assert applied["changed_sections"] == ["required_fields"] and applied["user_id"] == ADMIN
    assert isinstance(applied["duration_ms"], int | float)
    text_of_logs = json.dumps(logs, default=str)
    assert "primary_contact_email" not in text_of_logs  # field values / lists are not logged
    assert "legal_name" not in text_of_logs
