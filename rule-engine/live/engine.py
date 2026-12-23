"""Run live rules: one rule, a whole case through every rule, and each rule's Examples table as tests.

Semantics (services/mckesson-onboard-rules/FORMAT.md):
  * decision rule, data validation: the first statement that applies wins
  * data requirement: every statement that applies counts; a list-of-choices outcome collects the values,
    a yes/no outcome is yes if any applying statement sets it to yes
  * `Otherwise` applies only when no earlier statement applied
  * each statement's condition is a CEL expression, evaluated by CEL (common-expression-language)
  * a fact that was not given satisfies no condition (it is reported, not guessed)
  * a fact a rule's list can supply (address group from license state) is looked up when it was not given
"""

from __future__ import annotations

import calendar
import json
import os
import sys
import urllib.error
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
_RULES_SRC = HERE.parents[1] / "services/mckesson-onboard-rules/src"  # the rule service's parser and catalog
if _RULES_SRC.exists():
    sys.path.insert(0, str(_RULES_SRC))

import cel  # noqa: E402  (common-expression-language)
from onboard_rules.domain.catalog import (  # noqa: E402
    Catalog,
    Entry,
    ValueConversionError,
    convert_value,
    load_catalog,
)
from onboard_rules.domain.format import ParseError, Rule, parse_rule, typed_rows  # noqa: E402

from live.interpret import CannotRead, Compiled, Group, Step, compile_rule  # noqa: E402

SEED = _RULES_SRC / "onboard_rules/seed"


# ---------- where the rules come from ----------


class RuleServiceNotConfigured(RuntimeError):
    """The service key or the actor uid for the rule service is not set."""


@dataclass
class RuleSet:
    """Every rule and list, as markdown, with where it was read from."""

    texts: dict[str, str]
    source: str
    catalog: Catalog = field(default_factory=load_catalog)
    _rules: dict[str, Rule] = field(default_factory=dict)
    _compiled: dict[str, Compiled | CannotRead] = field(default_factory=dict)
    _programs: dict[tuple[str, int], tuple[Any, Any]] = field(default_factory=dict)

    @classmethod
    def from_api(
        cls, url: str = "http://127.0.0.1:8006", headers: Mapping[str, str] | None = None
    ) -> RuleSet:
        """Read the approved rules from the rule service. It refuses every call without its
        service key and the uid of the person reading (X-Service-Token, X-Actor-Uid): pass them as
        `headers`, or set ONBOARD_RULES_SERVICE_KEY and ONBOARD_RULES_ACTOR_UID."""
        if headers is None:
            headers = {
                "X-Service-Token": os.environ.get("ONBOARD_RULES_SERVICE_KEY", ""),
                "X-Actor-Uid": os.environ.get("ONBOARD_RULES_ACTOR_UID", ""),
            }
        missing = [name for name in ("X-Service-Token", "X-Actor-Uid") if not headers.get(name)]
        if missing:
            # never send a blank credential: the service would only answer 401/400 and the caller
            # would see "not reachable" and silently get the seed files
            raise RuleServiceNotConfigured(
                f"missing {', '.join(missing)}: set ONBOARD_RULES_SERVICE_KEY and "
                "ONBOARD_RULES_ACTOR_UID, or read the seed files (RuleSet.from_seed, --seed)"
            )

        def get(path: str) -> Any:
            req = urllib.request.Request(url + path, headers=dict(headers))
            with urllib.request.urlopen(req, timeout=5) as r:  # noqa: S310 - fixed local service URL
                return json.load(r)

        texts: dict[str, str] = {}
        page = 1
        while True:
            data = get(f"/rules?page={page}&page_size=100")
            for item in data["items"]:
                # the approved version in effect, not a draft someone is still editing
                versions = get(f"/rules/{item['id']}/versions")
                if versions:
                    texts[item["id"]] = versions[0]["content"]
            if page * 100 >= data["total"]:
                break
            page += 1
        return cls(texts, f"rule service at {url} (latest approved versions)")

    @classmethod
    def from_seed(cls, directory: Path = SEED) -> RuleSet:
        texts = {}
        for p in sorted(directory.rglob("*.md")):
            t = p.read_text(encoding="utf-8")
            texts[parse_rule(t).id] = t
        return cls(texts, f"seed files in {directory}")

    @classmethod
    def load(
        cls, url: str = "http://127.0.0.1:8006", headers: Mapping[str, str] | None = None
    ) -> RuleSet:
        try:
            return cls.from_api(url, headers)
        except (RuleServiceNotConfigured, urllib.error.HTTPError):
            # a refusal (401, 403, 400) is a fault to fix, not an outage: never hidden by a fall
            # back to the seed files, which would let an engine run on rules nobody approved
            raise
        except Exception as exc:  # noqa: BLE001 - any failure to reach the service means: fall back, and say so
            rs = cls.from_seed()
            rs.source += f" (the rule service was not reachable: {type(exc).__name__})"
            return rs

    def rule(self, rule_id: str) -> Rule:
        if rule_id not in self._rules:
            self._rules[rule_id] = parse_rule(self.texts[rule_id])
        return self._rules[rule_id]

    def lists(self) -> dict[str, Rule]:
        return {i: self.rule(i) for i in self.texts if self.rule(i).is_list}

    def compiled(self, rule_id: str) -> Compiled:
        if rule_id not in self._compiled:
            try:
                self._compiled[rule_id] = compile_rule(
                    self.rule(rule_id), self.catalog, self.lists()
                )
            except CannotRead as exc:
                self._compiled[rule_id] = exc
        got = self._compiled[rule_id]
        if isinstance(got, CannotRead):
            raise got
        return got

    def programs(self, rule_id: str, step: Step) -> tuple[Any, Any]:
        """The statement's condition compiled by CEL, once: (sure, possible)."""
        key = (rule_id, step.n)
        if key not in self._programs:
            self._programs[key] = (cel.compile(step.cel("sure")), cel.compile(step.cel("possible")))
        return self._programs[key]

    def runnable_ids(self) -> list[str]:
        return [i for i in self.texts if not self.rule(i).is_list]

    def list_rows(self, list_id: str) -> list[dict[str, Any]]:
        return typed_rows(self.rule(list_id), self.catalog)

    def order(self) -> list[str]:
        """Rules in the order they must run: a rule that uses another rule's outcome runs after it."""
        ids = self.runnable_ids()
        produced_by = {
            o: [i for i in ids if o in self.rule(i).produces]
            for i in ids
            for o in self.rule(i).produces
        }
        done: list[str] = []

        def visit(i: str, path: tuple[str, ...]) -> None:
            if i in done or i in path:
                return
            for u in self.rule(i).uses:
                for dep in produced_by.get(u, []):
                    visit(dep, (*path, i))
            done.append(i)

        for i in ids:
            visit(i, ())
        return done


# ---------- facts ----------


def typed_facts(raw: dict[str, Any], cat: Catalog) -> tuple[dict[str, Any], list[str]]:
    """Facts keyed by catalog name and typed. A fact may be given by its name or its label."""
    out: dict[str, Any] = {}
    problems: list[str] = []
    for k, v in raw.items():
        e = cat.entry(k) or cat.by_label(k)
        if e is None:
            problems.append(f"'{k}' is not a fact the catalog knows")
            continue
        if v is None or v == "":
            continue
        if isinstance(v, str):
            try:
                v = convert_value(e, v)
            except ValueConversionError as exc:
                problems.append(str(exc))
                continue
        elif isinstance(v, list):
            try:
                v = convert_value(e, ", ".join(map(str, v)))
            except ValueConversionError as exc:
                problems.append(str(exc))
                continue
        out[e.name] = v
    return out, problems


def _minus_months(d: date, months: int) -> date:
    y, m = divmod(d.year * 12 + d.month - 1 - months, 12)
    return date(y, m + 1, min(d.day, calendar.monthrange(y, m + 1)[1]))


# ---------- evaluating ----------


def _cel_facts(scope: dict[str, Any]) -> dict[str, Any]:
    """Facts as CEL values. Dates become ISO text, which CEL orders correctly."""
    return {
        k: (v.isoformat() if isinstance(v, date) else v) for k, v in scope.items() if v is not None
    }


def _windows(cond: Any, scope: dict[str, Any]) -> dict[str, str]:
    """Start dates of `within` windows. CEL has no calendar-month arithmetic, so this one step is done here."""
    if isinstance(cond, Group):
        out: dict[str, str] = {}
        for i in cond.items:
            out.update(_windows(i, scope))
        return out
    if cond.op != "within":
        return {}
    end = scope.get(cond.other or "")
    if end is None:
        return {cond.window: ""}
    start = end - timedelta(days=cond.days) if cond.days else _minus_months(end, cond.months)
    return {cond.window: start.isoformat()}


def _holds(
    step: Step, scope: dict[str, Any], programs: tuple[Any, Any]
) -> tuple[bool | None, set[str]]:
    """Does the statement's condition hold? Yes, no, or unknown (None) because a fact was not given.

    CEL evaluates the condition twice: `sure` (true only on facts that were given) and `possible` (true if
    it could still hold once the missing facts are known). Sure -> yes. Not possible -> no. Otherwise the
    statement cannot be judged, and the facts it reads that were not given are returned.
    """
    ctx = {"f": _cel_facts(scope), "w": _windows(step.cond, scope)}
    sure, possible = programs
    if sure.execute(ctx) is True:
        return True, set()
    if possible.execute(ctx) is not True:
        return False, set()
    return None, {f for f in step.cond.facts() if scope.get(f) is None}


def _derive(rule: Rule, rs: RuleSet, scope: dict[str, Any]) -> dict[str, str]:
    """A used fact that was not given, but that one of the rule's lists gives for a fact that was."""
    derived: dict[str, str] = {}
    for lid in rule.lists:
        if lid not in rs.texts:
            continue
        lst = rs.rule(lid)
        cols = [rs.catalog.entry(c) for c in lst.columns]
        for want in cols:
            if want is None or want.name not in rule.uses or scope.get(want.name) is not None:
                continue
            for key in cols:
                if key is None or key is want or scope.get(key.name) is None:
                    continue
                for row in rs.list_rows(lid):
                    if row.get(key.label) == scope[key.name]:
                        scope[want.name] = row.get(want.label)
                        derived[want.name] = (
                            f"{row.get(want.label)} (from the list '{lst.name}' for {key.label} {scope[key.name]})"
                        )
    return derived


def decide(rule_id: str, facts: dict[str, Any], rs: RuleSet) -> dict[str, Any]:
    """One rule against already-typed facts (keyed by catalog name)."""
    rule = rs.rule(rule_id)
    base = {
        "rule_id": rule_id,
        "rule_name": rule.name,
        "rule_version": rule.version,
        "effective": rule.effective,
    }
    try:
        comp = rs.compiled(rule_id)
    except CannotRead as exc:
        return {**base, "status": "cannot_run", "reason": str(exc)}

    scope = {k: v for k, v in facts.items() if k in rule.uses}
    derived = _derive(rule, rs, scope)
    if "evaluation_date" in rule.uses and scope.get("evaluation_date") is None:
        scope["evaluation_date"] = date.today()
        derived["evaluation_date"] = (
            f"{date.today().isoformat()} (today, because no evaluation date was given)"
        )

    missing: set[str] = set()
    outputs: dict[str, Any] = {}
    value_sources: dict[str, dict[str, int]] = {}  # outcome -> value -> the statement that gave it
    decided_by: list[Step] = []
    applied_any = False
    for s in comp.steps:
        if s.head == "otherwise":
            applies = not applied_any
        elif s.head == "always":
            applies = True
        else:
            state, unknown = _holds(s, scope, rs.programs(rule_id, s))
            missing |= (
                unknown  # this statement could not be judged: these facts would have settled it
            )
            applies = state is True
        if not applies:
            continue
        took = False
        for e in s.effects:
            if e.mode == "set":
                if e.outcome not in outputs:
                    outputs[e.outcome] = e.value
                    took = True
                elif comp.collects and e.value is True and outputs[e.outcome] is False:
                    outputs[e.outcome] = (
                        True  # a yes/no requirement is yes if any applying statement says yes
                    )
                    took = True
            else:
                values = list(e.value or ())
                if e.mode == "lookup":
                    key = scope.get(e.key_fact or "")
                    if key is None:
                        missing.add(e.key_fact or "")
                        continue
                    ke, oe = rs.catalog.entry(e.key_fact or ""), rs.catalog.entry(e.outcome)
                    values = next(
                        (
                            r.get(oe.label) or []
                            for r in rs.list_rows(e.list_id or "")
                            if r.get(ke.label) == key
                        ),
                        [],
                    )
                bucket = outputs.setdefault(e.outcome, [])
                for v in values:
                    if v not in bucket:
                        bucket.append(v)
                        value_sources.setdefault(e.outcome, {})[str(v)] = s.n
                took = took or bool(values)
        if took or s.head != "always":
            applied_any = applied_any or s.head != "always"
        if took:
            decided_by.append(s)
        if took and not comp.collects:
            break  # first statement that applies wins

    not_given = sorted(u for u in rule.uses if scope.get(u) is None)
    status = "decided" if outputs else "no_statement_applied"
    if missing:
        # an earlier statement could not be judged, so a later one (often Otherwise) answered in its place
        status = "decided_without_all_facts" if outputs else "needs_facts"
    return {
        **base,
        "status": status,
        "outputs": {k: _plain(v) for k, v in outputs.items()},
        "value_sources": value_sources,
        "decided_by": [
            {"statement": s.n, "text": s.text, "read_as": s.show(), "cel": s.cel()}
            for s in decided_by
        ],
        "facts_used": {k: _plain(v) for k, v in scope.items() if v is not None},
        "looked_up": derived,
        "facts_not_given": not_given,
        "missing_facts_that_could_change_this": sorted(missing),
    }


def _plain(v: Any) -> Any:
    return v.isoformat() if isinstance(v, date) else v


def evaluate(rule_id: str, raw_facts: dict[str, Any], rs: RuleSet) -> dict[str, Any]:
    facts, problems = typed_facts(raw_facts, rs.catalog)
    if problems:
        return {"rule_id": rule_id, "status": "bad_facts", "problems": problems}
    return decide(rule_id, facts, rs)


def evaluate_case(raw_facts: dict[str, Any], rs: RuleSet) -> dict[str, Any]:
    """Every rule, in dependency order. A rule's outcome feeds the rules that use it."""
    facts, problems = typed_facts(raw_facts, rs.catalog)
    if problems:
        return {"status": "bad_facts", "problems": problems}
    scope = dict(facts)
    results = []
    outcomes: dict[str, list[dict[str, Any]]] = {}
    for rid in rs.order():
        d = decide(rid, scope, rs)
        results.append(d)
        for name, value in (d.get("outputs") or {}).items():
            outcomes.setdefault(name, []).append(
                {"rule": rid, "value": value, "status": d["status"]}
            )
            # a value the caller gave is not overwritten; an answer reached without all its facts is not
            # passed on, so the rules that depend on it report it as missing instead of building on it
            if name not in facts and d["status"] == "decided":
                scope[name] = value
        for name, text in (d.get("looked_up") or {}).items():
            if name not in facts and name != "evaluation_date":
                e = rs.catalog.entry(name)
                if e is not None:
                    scope[name] = convert_value(e, text.split(" (", 1)[0])
    return {
        "status": "evaluated",
        "source": rs.source,
        "order": rs.order(),
        "outcomes": outcomes,
        "rules": results,
    }


# ---------- examples as tests ----------


def extract_cases(rule_id: str, rs: RuleSet) -> list[dict[str, Any]]:
    """The test cases a rule carries in its Examples table.

    Each row becomes one case: the columns that are facts the rule uses are the inputs, the columns that are
    outcomes the rule produces are the expected result. Cells are typed by the catalog (`$21,000,001` -> a
    number, `Yes` -> true); an empty cell leaves the fact unset.
    """
    rule = rs.rule(rule_id)
    cases = []
    for raw, row in zip(rule.examples.rows, typed_rows(rule, rs.catalog), strict=True):
        facts: dict[str, Any] = {}
        expected: dict[str, Any] = {}
        for label, v in list(row.items())[1:]:
            e: Entry | None = rs.catalog.by_label(label)
            if e is None:
                continue
            if e.name in rule.produces:
                expected[e.name] = v
            elif v is not None:
                facts[e.name] = v
        cases.append({"example": raw[0], "facts": facts, "expected": expected})
    return cases


def run_examples(rule_id: str, rs: RuleSet) -> dict[str, Any]:
    """Feed every extracted case to the engine and compare what it decides with what the example expects."""
    rule = rs.rule(rule_id)
    try:
        rs.compiled(rule_id)
        cases = extract_cases(rule_id, rs)
    except (CannotRead, ParseError, ValueConversionError) as exc:
        return {
            "rule_id": rule_id,
            "status": "cannot_run",
            "reason": str(exc),
            "passed": 0,
            "total": len(rule.examples.rows),
        }
    results = []
    for c in cases:
        d = decide(rule_id, c["facts"], rs)
        got = d.get("outputs", {})
        expected = {k: _plain(v) for k, v in c["expected"].items()}
        results.append(
            {
                "example": c["example"],
                "pass": all(_same(got.get(k), v) for k, v in expected.items()),
                "facts": {k: _plain(v) for k, v in c["facts"].items()},
                "expected": expected,
                "got": got,
                "engine_status": d["status"],
                "decided_by": [s["statement"] for s in d.get("decided_by", [])],
            }
        )
    return {
        "rule_id": rule_id,
        "status": "ran",
        "passed": sum(r["pass"] for r in results),
        "total": len(results),
        "results": results,
    }


def verify(rule_id: str, rs: RuleSet) -> dict[str, Any]:
    """Check that a rule works: read it, pull the test cases out of its Examples, run them, give a verdict.

    verified   every example gives the outcome its row expects
    failed     at least one example gives a different outcome (the statements and the examples disagree)
    cannot_run the engine will not run the rule (a statement or an example value it cannot read)
    """
    rule = rs.rule(rule_id)
    head = {
        "rule_id": rule_id,
        "name": rule.name,
        "kind": rule.kind,
        "version": rule.version,
        "source": rs.source,
    }
    how = explain(rule_id, rs)
    if not how["runnable"]:
        return {**head, "verdict": "cannot_run", "reason": how["reason"]}
    run = run_examples(rule_id, rs)
    if run["status"] != "ran":
        return {**head, "verdict": "cannot_run", "reason": run["reason"]}
    used: dict[int, list[str]] = {}
    for r in run["results"]:
        for n in r["decided_by"]:
            used.setdefault(n, []).append(r["example"])
    statements = [{**st, "exercised_by": used.get(st["statement"], [])} for st in how["statements"]]
    untested = [st["statement"] for st in statements if not st["exercised_by"]]
    failed = [r for r in run["results"] if not r["pass"]]
    summary = f"{run['passed']} of {run['total']} examples give the expected outcome."
    if untested:
        summary += f" No example exercises statement{'s' if len(untested) > 1 else ''} {', '.join(map(str, untested))}."
    return {
        **head,
        "verdict": "failed" if failed else "verified",
        "summary": summary,
        "how_statements_combine": how["how_statements_combine"],
        "statements": statements,
        "untested_statements": untested,
        "examples": run["results"],
    }


def _same(got: Any, want: Any) -> bool:
    if isinstance(want, list):
        return isinstance(got, list) and sorted(got) == sorted(want)
    return bool(got == want)


def explain(rule_id: str, rs: RuleSet) -> dict[str, Any]:
    """How the engine reads each statement, so a person can check the reading."""
    rule = rs.rule(rule_id)
    try:
        comp = rs.compiled(rule_id)
    except CannotRead as exc:
        return {"rule_id": rule_id, "runnable": False, "reason": str(exc)}
    return {
        "rule_id": rule_id,
        "runnable": True,
        "kind": rule.kind,
        "how_statements_combine": "every statement that applies counts"
        if comp.collects
        else "the first statement that applies wins",
        "statements": [
            {
                "statement": s.n,
                "text": s.text,
                "read_as": s.show(),
                "cel": s.cel(),
                "notes": list(s.notes),
            }
            for s in comp.steps
        ],
    }
