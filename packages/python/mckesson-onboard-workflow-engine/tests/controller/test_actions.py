"""Action payloads: the params mapping, its checks, and the payloads built from it."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest

from tests.mini import mini
from workflow_engine.actions import current_role, plan_actions
from workflow_engine.condition_eval import EvalContext
from workflow_engine.rules import NoRules
from workflow_engine.snapshot.parse import SnapshotError, parse_snapshot
from workflow_engine.state.models import OnboardingState

LOOKUP_SCHEMA = {
    "type": "object",
    "properties": {"legal_name": {"type": "string"}, "address": {"type": "object"}},
    "required": ["legal_name"],
    "additionalProperties": False,
}


def action(kind: str, position: int, params: dict[str, Any], **target: Any) -> dict[str, Any]:
    if kind == "create_task" and "role" not in params and "user_type" not in params:
        params = {"role": "onboarding.specialist", "user_type": "internal", **params}
    base: dict[str, Any] = {
        "position": position,
        "fires_when": "on_start",
        "action_type": kind,
        "queue": None,
        "adapter_operation": None,
        "template": None,
        "audience": None,
        "params": params,
        "param_schema": None,
    }
    return {**base, **target}


def snapshot_with(*actions: dict[str, Any]) -> dict[str, Any]:
    raw = mini()
    raw["data_fields"] += [
        {"field_key": "legal_name", "data_type": "text", "writer_role": "customer"},
        {"field_key": "address", "data_type": "json", "writer_role": "customer"},
    ]
    raw["steps"][1]["actions"] = list(actions)  # S02
    return raw


STATE = OnboardingState(
    values={
        "legal_name": "Patel Ophthalmology",
        "address": {"city": "Austin"},
        "email": "a@b.test",
    },
    attributes={"tenant_name": "Patel", "opportunity_id": "006-1", "customer_type": "gpo"},
    events_seen=frozenset({"e.start"}),
)


def plan(raw: dict[str, Any], state: OnboardingState = STATE, when: str = "on_start") -> Any:
    snapshot = parse_snapshot(raw)
    ctx = EvalContext(snapshot, state, NoRules())
    return plan_actions(snapshot.step("S02"), ctx, run_no=1, fires_when=when)


def lookup(**kw: Any) -> dict[str, Any]:
    params = {"inputs": {"legal_name": {"field": "legal_name"}, "address": {"field": "address"}}}
    return action(
        "call_adapter",
        1,
        params,
        adapter_operation="lexisnexis.lookup",
        param_schema=LOOKUP_SCHEMA,
        **kw,
    )


def test_an_adapter_call_takes_its_inputs_from_the_data_fields() -> None:
    (planned,) = plan(snapshot_with(lookup()))
    assert planned.action_type == "call_adapter" and planned.target == "lexisnexis.lookup"
    assert planned.payload == {
        "operation": "lexisnexis.lookup",
        "inputs": {"legal_name": "Patel Ophthalmology", "address": {"city": "Austin"}},
    }
    assert planned.missing == ()


def test_a_task_gets_a_title_and_context_from_fields_the_case_and_fixed_values() -> None:
    params = {
        "title": "Approve primary contact",
        "context": {
            "Contact email": {"field": "email"},
            "Tenant": {"case": "tenant_name"},
            "Opportunity": {"case": "opportunity_id"},
            "Reason": {"value": "new customer"},
        },
    }
    (planned,) = plan(snapshot_with(action("create_task", 1, params)))
    assert planned.target == "onboarding.specialist"
    assert planned.payload == {
        "role": "onboarding.specialist",
        "user_type": "internal",
        "title": "Approve primary contact",
        "context": {
            "Contact email": "a@b.test",
            "Tenant": "Patel",
            "Opportunity": "006-1",
            "Reason": "new customer",
        },
        "step": "S02",
    }


def test_a_task_for_a_renamed_role_is_made_for_its_current_key() -> None:
    # The published onboarding_v2 version 1 names sales.account_manager; the role is bd.sales_ae
    # since ROLE_0004, and a published version cannot change.
    params = {"role": "sales.account_manager", "user_type": "internal", "title": "Sales review"}
    (planned,) = plan(snapshot_with(action("create_task", 1, params)))
    assert planned.target == "bd.sales_ae"
    assert planned.payload["role"] == "bd.sales_ae"
    assert current_role("onboarding.specialist") == "onboarding.specialist"


def test_a_task_can_name_the_event_that_completing_it_raises() -> None:
    params = {"on_complete": {"event": "command_center.contact.decided"}}
    (planned,) = plan(snapshot_with(action("create_task", 1, params, queue="q")))
    assert planned.payload["on_complete"] == {"event": "command_center.contact.decided"}
    (plain,) = plan(snapshot_with(action("create_task", 1, {}, queue="q")))
    assert "on_complete" not in plain.payload


def test_on_complete_is_only_for_a_task_and_must_name_an_event() -> None:
    bad: list[dict[str, Any]] = [
        {"on_complete": {"event": ""}},
        {"on_complete": {"x": "a.b"}},
        {"on_complete": "a.b"},
        {"on_complete": {"event": "a.b", "status": 3}},
        {"on_complete": {"event": "a.b", "data": "x"}},
        {"on_complete": {"event": "a.b", "other": 1}},
    ]
    for params in bad:
        raw = snapshot_with(action("create_task", 1, params, queue="q"))
        with pytest.raises(SnapshotError) as caught:
            parse_snapshot(raw)
        assert any("on_complete" in p for p in caught.value.problems), params
    notice = action("send_notice", 1, {"on_complete": {"event": "a.b"}}, template="t", audience="c")
    with pytest.raises(SnapshotError):
        parse_snapshot(snapshot_with(notice))


def test_an_answer_that_ends_the_case_names_its_reason_and_may_need_a_note() -> None:
    ends = {
        "status": "terminate",
        "label": "Terminate the case",
        "event": "command_center.onboarding.cancelled",
        "reason": "terminated_by_person",
        "requires_note": True,
    }
    params = {"answers": [{"status": "ok", "label": "Fine"}, ends]}
    (planned,) = plan(snapshot_with(action("create_task", 1, params, queue="q")))
    assert planned.payload["answers"][1]["reason"] == "terminated_by_person"
    for bad in ({**ends, "reason": 3}, {**ends, "requires_note": "yes"}, {**ends, "other": 1}):
        raw = snapshot_with(action("create_task", 1, {"answers": [bad]}, queue="q"))
        with pytest.raises(SnapshotError) as caught:
            parse_snapshot(raw)
        assert any("answer" in p for p in caught.value.problems), bad


def test_an_answer_may_ask_for_values_and_for_an_owner() -> None:
    ask = {"status": "fix", "label": "Fix", "ask_values": ["legal_name"], "ask_owner": True}
    (planned,) = plan(snapshot_with(action("create_task", 1, {"answers": [ask]}, queue="q")))
    assert planned.payload["answers"][0]["ask_values"] == ["legal_name"]
    for bad in (
        {**ask, "ask_values": "legal_name"},
        {**ask, "ask_values": [1]},
        {**ask, "ask_owner": 1},
    ):
        raw = snapshot_with(action("create_task", 1, {"answers": [bad]}, queue="q"))
        with pytest.raises(SnapshotError):
            parse_snapshot(raw)


def test_a_task_may_carry_an_open_question() -> None:
    params = {"title": "Do it", "open_question": "Not decided how the answer comes back"}
    (planned,) = plan(snapshot_with(action("create_task", 1, params, queue="q")))
    assert planned.payload["open_question"] == "Not decided how the answer comes back"
    for bad in (3, "  "):
        raw = snapshot_with(action("create_task", 1, {"open_question": bad}, queue="q"))
        with pytest.raises(SnapshotError):
            parse_snapshot(raw)


def test_a_task_may_ask_to_be_given_round_robin_to_the_people_of_a_role() -> None:
    params = {"title": "Do it", "assign_round_robin": "onboarding.specialist"}
    (planned,) = plan(snapshot_with(action("create_task", 1, params, queue="q")))
    assert planned.payload["assign_round_robin"] == "onboarding.specialist"
    (plain,) = plan(snapshot_with(action("create_task", 1, {"title": "Do it"}, queue="q")))
    assert "assign_round_robin" not in plain.payload  # left out: addressed to the role only
    for bad in (3, "", "Onboarding Specialist"):
        raw = snapshot_with(action("create_task", 1, {"assign_round_robin": bad}, queue="q"))
        with pytest.raises(SnapshotError) as caught:
            parse_snapshot(raw)
        assert any("assign_round_robin" in p for p in caught.value.problems), bad


def test_a_task_may_ask_for_the_case_owner_to_be_picked_by_the_system() -> None:
    params = {"title": "Assign", "auto_assign_owner": "onboarding.specialist"}
    (planned,) = plan(snapshot_with(action("create_task", 1, params, queue="q")))
    assert planned.payload["auto_assign_owner"] == "onboarding.specialist"
    (plain,) = plan(snapshot_with(action("create_task", 1, {"title": "Assign"}, queue="q")))
    assert "auto_assign_owner" not in plain.payload
    for bad in (3, "", "Onboarding Specialist"):
        raw = snapshot_with(action("create_task", 1, {"auto_assign_owner": bad}, queue="q"))
        with pytest.raises(SnapshotError) as caught:
            parse_snapshot(raw)
        assert any("auto_assign_owner" in p for p in caught.value.problems), bad


def test_a_task_for_a_person_carries_the_role_and_the_kind_of_user() -> None:
    internal = {"role": "onboarding.specialist", "user_type": "internal"}
    external = {"role": "primary", "user_type": "external"}
    for params in (internal, external):
        (planned,) = plan(snapshot_with(action("create_task", 1, params, queue="q")))
        assert planned.payload["role"] == params["role"]
        assert planned.payload["user_type"] == params["user_type"]
    (plain,) = plan(snapshot_with(action("create_task", 1, {}, queue="q")))
    assert "priority" not in plain.payload  # left out: the task gets the default, 1
    (urgent,) = plan(snapshot_with(action("create_task", 1, {"priority": 5})))
    assert urgent.payload["priority"] == 5


def test_the_role_and_user_type_of_a_task_are_both_given_and_valid() -> None:
    bad: list[tuple[dict[str, Any], str]] = [
        ({"role": "onboarding.specialist"}, "both 'role' and 'user_type'"),
        ({"user_type": "internal"}, "both 'role' and 'user_type'"),
        ({"role": "onboarding.specialist", "user_type": "internal", "priority": 0}, "priority"),
        (
            {"role": "onboarding.specialist", "user_type": "internal", "priority": "high"},
            "priority",
        ),
        ({"role": "onboarding.specialist", "user_type": "internal", "priority": True}, "priority"),
        ({"role": "x", "user_type": "staff"}, "user_type is one of internal, external"),
        ({"role": "Onboarding Specialist", "user_type": "internal"}, "role is a role key"),
        ({"role": "", "user_type": "internal"}, "role is a role key"),
        ({"role": 3, "user_type": "external"}, "role is a role key"),
    ]
    for params, message in bad:
        raw = snapshot_with(action("create_task", 1, params, queue="q"))
        with pytest.raises(SnapshotError) as caught:
            parse_snapshot(raw)
        assert any(message in p for p in caught.value.problems), (params, caught.value.problems)
    # not for the other kinds of action
    notice = action(
        "send_notice", 1, {"role": "a", "user_type": "internal"}, template="t", audience="c"
    )
    with pytest.raises(SnapshotError):
        parse_snapshot(snapshot_with(notice))


def test_a_task_may_name_the_status_and_data_of_the_event_it_raises() -> None:
    params = {
        "on_complete": {"event": "a.b", "status": "resolved", "data": {"document_type": "w_9"}}
    }
    (planned,) = plan(snapshot_with(action("create_task", 1, params, queue="q")))
    assert planned.payload["on_complete"] == params["on_complete"]


def test_a_task_with_no_title_is_named_after_its_step() -> None:
    (planned,) = plan(snapshot_with(action("create_task", 1, {}, queue="q")))
    assert planned.payload["title"] == "Lookups"


def test_a_notice_names_its_template_audience_and_variables() -> None:
    params = {"variables": {"onboarding_ref": {"case": "opportunity_id"}}}
    (planned,) = plan(
        snapshot_with(action("send_notice", 1, params, template="t1", audience="customer"))
    )
    assert planned.payload == {
        "template": "t1",
        "audience": "customer",
        "variables": {"onboarding_ref": "006-1"},
    }


def test_an_input_without_a_value_is_listed_as_missing_and_left_out() -> None:
    state = OnboardingState(values={"legal_name": "Patel"}, events_seen=STATE.events_seen)
    (planned,) = plan(snapshot_with(lookup()), state)
    assert planned.missing == ("address",)
    assert planned.payload["inputs"] == {"legal_name": "Patel"}


def test_only_the_actions_that_fire_now_are_planned() -> None:
    done = action("create_task", 2, {}, queue="q")
    done["fires_when"] = "on_done"
    raw = snapshot_with(lookup(), done)
    assert [p.position for p in plan(raw, when="on_start")] == [1]
    assert [p.position for p in plan(raw, when="on_done")] == [2]


def test_only_if_decides_whether_a_notice_is_planned() -> None:
    notice = action(
        "send_notice", 1, {"only_if": {"fact": "started"}}, template="t", audience="customer"
    )
    assert len(plan(snapshot_with(notice))) == 1
    assert plan(snapshot_with(notice), OnboardingState()) == []


def test_the_same_inputs_give_the_same_key_and_different_inputs_another() -> None:
    first = plan(snapshot_with(lookup()))[0]
    again = plan(snapshot_with(lookup()))[0]
    other = plan(
        snapshot_with(lookup()),
        OnboardingState(
            values={"legal_name": "Other", "address": {}}, events_seen=STATE.events_seen
        ),
    )[0]
    assert first.idempotency_key == again.idempotency_key
    assert first.idempotency_key != other.idempotency_key
    assert first.idempotency_key.startswith("S02:1:on_start:1:")


def test_numbers_and_dates_become_json_values() -> None:
    state = OnboardingState(values={"legal_name": Decimal("1.50"), "address": {}})
    (planned,) = plan(snapshot_with(lookup()), state)
    assert planned.payload["inputs"]["legal_name"] == "1.50"


@pytest.mark.parametrize(
    ("params", "message"),
    [
        ({"inputs": {"legal_name": {"field": "nope"}}}, "no data field 'nope'"),
        ({"inputs": {"legal_name": {"case": "nope"}}}, "no case attribute 'nope'"),
        ({"inputs": {"legal_name": {"field": "a", "case": "b"}}}, "exactly one of"),
        ({"inputs": {"legal_name": {"what": 1}}}, "unknown source"),
        ({"inputs": ["legal_name"]}, "must map a name to a source"),
        ({"inputs": {"legal_name": {"field": "legal_name"}}, "color": 1}, "unknown param 'color'"),
        ({"inputs": {}}, "input 'legal_name' is required by the operation"),
        (
            {"inputs": {"legal_name": {"field": "legal_name"}, "zip": {"value": "1"}}},
            "input 'zip' is not one the operation takes",
        ),
        (
            {"inputs": {"legal_name": {"field": "legal_name"}}, "only_if": {"fact": 3}},
            "only_if",
        ),
        (
            {"inputs": {"legal_name": {"field": "legal_name"}}, "once": "yes"},
            "once is true or false",
        ),
        (
            {"inputs": {"legal_name": {"field": "legal_name"}}, "once": True},
            "once is true or false, on an on_event action",  # this one is on_start
        ),
    ],
)
def test_a_mistake_in_the_params_is_found_when_the_snapshot_is_read(
    params: dict[str, Any], message: str
) -> None:
    raw = snapshot_with(
        action("call_adapter", 1, params, adapter_operation="x.y", param_schema=LOOKUP_SCHEMA)
    )
    with pytest.raises(SnapshotError) as caught:
        parse_snapshot(raw)
    assert any(message in p for p in caught.value.problems), caught.value.problems


def test_only_if_that_names_a_fact_that_does_not_exist_is_refused() -> None:
    notice = action(
        "send_notice", 1, {"only_if": {"fact": "nope"}}, template="t", audience="customer"
    )
    with pytest.raises(SnapshotError) as caught:
        parse_snapshot(snapshot_with(notice))
    assert any("no fact nope" in p for p in caught.value.problems)


def test_a_task_or_notice_without_params_is_fine() -> None:
    raw = snapshot_with(
        action("create_task", 1, {}, queue="q"),
        action("send_notice", 2, {}, template="t", audience="customer"),
    )
    assert len(plan(raw)) == 2


def test_an_identifier_source_sends_a_verified_number_else_an_unverified_one() -> None:
    action_ = action(
        "call_adapter",
        1,
        {"inputs": {"npi": {"identifier": "npi"}}},
        adapter_operation="npi.lookup",
    )
    raw = snapshot_with(action_)
    both = OnboardingState(
        identifiers={"npi": ("VERIFIED",)}, unverified_identifiers={"npi": ("UNVERIFIED",)}
    )
    assert plan(raw, both)[0].payload["inputs"] == {"npi": "VERIFIED"}
    only_unverified = OnboardingState(unverified_identifiers={"npi": ("U-1", "U-2")})
    assert plan(raw, only_unverified)[0].payload["inputs"] == {"npi": "U-1"}
    nothing = plan(raw, OnboardingState())[0]
    assert nothing.missing == ("npi",) and nothing.payload["inputs"] == {}


def test_an_identifier_source_must_name_a_type() -> None:
    bad = action(
        "call_adapter", 1, {"inputs": {"npi": {"identifier": ""}}}, adapter_operation="x.y"
    )
    with pytest.raises(SnapshotError) as caught:
        parse_snapshot(snapshot_with(bad))
    assert any("identifier source names a type" in p for p in caught.value.problems)


def test_a_missing_source_lists_the_fields_that_have_no_value_and_is_left_out_when_none() -> None:
    params = {"context": {"Missing fields": {"missing": ["legal_name", "address", "email"]}}}
    raw = snapshot_with(action("create_task", 1, params))
    some = OnboardingState(values={"legal_name": "Patel"})
    assert plan(raw, some)[0].payload["context"] == {"Missing fields": "address, email"}
    nothing_missing = OnboardingState(
        values={"legal_name": "P", "address": {"city": "A"}, "email": "a@b.test"}
    )
    (planned,) = plan(raw, nothing_missing)
    assert planned.payload["context"] == {}
    assert planned.missing == (), "nothing missing is not an input that is missing: it never holds"


def test_a_missing_source_names_data_fields_that_exist() -> None:
    bad = action("create_task", 1, {"context": {"Missing fields": {"missing": ["no_such"]}}})
    with pytest.raises(SnapshotError) as caught:
        parse_snapshot(snapshot_with(bad))
    assert any("no data field 'no_such'" in p for p in caught.value.problems)


def test_a_missing_source_is_a_list_of_field_keys() -> None:
    for arg in ("legal_name", [], [1]):
        bad = action("create_task", 1, {"context": {"Missing fields": {"missing": arg}}})
        with pytest.raises(SnapshotError) as caught:
            parse_snapshot(snapshot_with(bad))
        assert any("missing source" in p for p in caught.value.problems), arg


def test_an_optional_source_is_shown_when_it_has_a_value_and_never_holds_the_action() -> None:
    params = {"context": {"Result": {"optional": "address"}, "Name": {"field": "legal_name"}}}
    raw = snapshot_with(action("create_task", 1, params))
    (with_value,) = plan(raw, OnboardingState(values={"legal_name": "P", "address": {"a": 1}}))
    assert with_value.payload["context"] == {"Result": {"a": 1}, "Name": "P"}
    (without,) = plan(raw, OnboardingState(values={"legal_name": "P"}))
    assert without.payload["context"] == {"Name": "P"} and without.missing == ()


def test_an_optional_source_names_a_data_field_that_exists() -> None:
    bad = action("create_task", 1, {"context": {"Result": {"optional": "no_such"}}})
    with pytest.raises(SnapshotError) as caught:
        parse_snapshot(snapshot_with(bad))
    assert any("no data field 'no_such'" in p for p in caught.value.problems)


def test_optional_and_missing_sources_belong_to_what_a_task_shows_not_to_a_call() -> None:
    """A call input silently dropped would fail only when the call runs: refused at parse."""
    for src in ({"optional": "address"}, {"missing": ["address"]}):
        bad = action("call_adapter", 1, {"inputs": {"address": src}})
        with pytest.raises(SnapshotError) as caught:
            parse_snapshot(snapshot_with(bad))
        assert any("only for what a task or notice shows" in p for p in caught.value.problems), src


def test_customer_type_in_decides_by_the_type_of_the_onboarding() -> None:
    notice = action(
        "send_notice",
        1,
        {"only_if": {"customer_type_in": ["gpo", "ltc_facility"]}},
        template="t",
        audience="customer",
    )
    assert len(plan(snapshot_with(notice))) == 1, "the state is a gpo"
    other = OnboardingState(attributes={"customer_type": "other"})
    assert plan(snapshot_with(notice), other) == []


def test_generation_of_sends_a_task_again_for_each_version_of_a_decision() -> None:
    def ask() -> dict[str, Any]:
        task = action(
            "create_task",
            1,
            {"title": "Review", "when": {"event_seen": "e.start"}, "generation_of": "k"},
        )
        task["fires_when"] = "on_event"
        return task

    def keys(version: int) -> str:
        state = OnboardingState(
            events_seen=frozenset({"e.start"}), decision_versions={"k": version}
        )
        return plan(snapshot_with(ask()), state, when="on_event")[0].idempotency_key

    assert keys(1) == keys(1)
    assert keys(1) != keys(2), "a restart is a new version of the decision: asked again"


def test_once_sends_a_call_once_for_the_case_and_not_again_for_each_run_of_the_step() -> None:
    def send(*, once: bool) -> dict[str, Any]:
        params: dict[str, Any] = {"inputs": {}, "when": {"event_seen": "e.start"}}
        if once:
            params["once"] = True
        call = action("call_adapter", 1, params, adapter_operation="x.y")
        call["fires_when"] = "on_event"
        return call

    def key(run_no: int, *, once: bool) -> str:
        snapshot = parse_snapshot(snapshot_with(send(once=once)))
        ctx = EvalContext(snapshot, STATE, NoRules())
        (planned,) = plan_actions(snapshot.step("S02"), ctx, run_no=run_no, fires_when="on_event")
        return planned.idempotency_key

    assert key(1, once=True) == key(2, once=True), "a restart does not send it again"
    assert key(1, once=False) != key(2, once=False), "without once, each run sends"
    assert key(1, once=True) != key(1, once=False)


def test_once_keeps_one_key_when_the_case_data_and_the_run_change_after_the_first_send() -> None:
    """The product decision for the signing packets (S42, S45): pre-filled once for the case,
    whatever changes after (a corrected field, a re-review, a restart)."""
    call = action(
        "call_adapter",
        1,
        {
            "inputs": {"legal_name": {"field": "legal_name"}},
            "when": {"event_seen": "e.start"},
            "once": True,
        },
        adapter_operation="x.y",
    )
    call["fires_when"] = "on_event"
    snapshot = parse_snapshot(snapshot_with(call))

    def key(state: OnboardingState, run_no: int) -> str:
        ctx = EvalContext(snapshot, state, NoRules())
        (planned,) = plan_actions(snapshot.step("S02"), ctx, run_no=run_no, fires_when="on_event")
        return planned.idempotency_key

    corrected = OnboardingState(
        values={**STATE.values, "legal_name": "Patel Eye Associates"},
        attributes=STATE.attributes,
        events_seen=STATE.events_seen,
    )
    first = key(STATE, 1)
    assert ":once:" in first
    assert key(corrected, 1) == first, "a corrected input does not queue a second send"
    assert key(corrected, 4) == first, "nor does a later run of the step"
