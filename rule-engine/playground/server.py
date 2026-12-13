"""Rule playground: a local web page to pick a rule, enter its facts and run it through the engine.

    python playground/server.py              rules from the rule service (seed files if it is down)
    python playground/server.py --seed       rules from the seed files only
    python playground/server.py --port 8010

Then open http://127.0.0.1:8010. Standard library only; it binds to 127.0.0.1 and saves nothing.

    GET  /                          the page (index.html)
    GET  /api/rules                 every rule, and whether the engine can run it (and why not)
    GET  /api/rules/{id}            one input per fact in `uses`, the statements, the examples
    POST /api/rules/{id}/evaluate   {"facts": {...}} -> outcome, deciding statement, status
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import traceback
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))  # rule-engine/, so `live` imports

from live import engine  # noqa: E402

PAGE = HERE / "index.html"
MAX_BODY = 64 * 1024


class Rules:
    """Where the rules come from. Reloaded from the service on every request, so approved edits
    show at once."""

    def __init__(self, url: str, seed_only: bool) -> None:
        self.url = url
        self._seed = engine.RuleSet.from_seed() if seed_only else None

    def load(self) -> engine.RuleSet:
        return self._seed or engine.RuleSet.load(self.url)


def _derivable(rule: Any, rs: engine.RuleSet) -> dict[str, str]:
    """Facts the rule's lists can supply from another fact the rule uses (address group from the
    license state)."""
    out: dict[str, str] = {}
    for lid in rule.lists:
        if lid not in rs.texts:
            continue
        lst = rs.rule(lid)
        cols = [c for c in lst.columns if c in rule.uses]
        for want in cols:
            # the engine can look either column up from the other, but only a fact the customer
            # does not supply (collected: false, e.g. address group) is meant to be looked up
            entry = rs.catalog.entry(want)
            if entry is None or entry.collected:
                continue
            keys = [k for k in cols if k != want]
            if keys:
                labels = [rs.catalog.entry(k).label if rs.catalog.entry(k) else k for k in keys]
                out[want] = (
                    f"Looked up from the list '{lst.name}' when {' or '.join(labels)} is given"
                )
    return out


def list_rules(rs: engine.RuleSet) -> dict[str, Any]:
    rows = []
    for rid in rs.runnable_ids():
        r = rs.rule(rid)
        ex = engine.explain(rid, rs)
        rows.append(
            {
                "id": rid,
                "name": r.name,
                "kind": r.kind,
                "version": r.version,
                "inputs": len(r.uses),
                "runnable": ex["runnable"],
                "reason_not_runnable": ex.get("reason"),
            }
        )
    rows.sort(key=lambda x: (not x["runnable"], x["name"].lower()))
    return {"source": rs.source, "rules": rows}


def rule_detail(rid: str, rs: engine.RuleSet) -> dict[str, Any]:
    r = rs.rule(rid)
    derivable = _derivable(r, rs)
    inputs = []
    for name in r.uses:
        e = rs.catalog.entry(name)
        if e is None:
            inputs.append({"name": name, "label": name, "type": "text", "values": []})
            continue
        inputs.append(
            {
                "name": e.name,
                "label": e.label,
                "type": e.type,
                "values": list(e.allowed_values()),
                "description": e.description,
                "is_outcome": e.is_outcome,  # set by another rule; given here by hand
                "derived": derivable.get(e.name),
                "defaults_to_today": e.name == "evaluation_date",
            }
        )
    outputs = []
    for name in r.produces:
        e = rs.catalog.entry(name)
        outputs.append({"name": name, "label": e.label if e else name})
    try:
        examples = [
            {
                "example": c["example"],
                "facts": {k: engine._plain(v) for k, v in c["facts"].items()},
                "expected": {k: engine._plain(v) for k, v in c["expected"].items()},
            }
            for c in engine.extract_cases(rid, rs)
        ]
    except Exception as exc:  # noqa: BLE001 - an unreadable Examples table should not hide the form
        examples = []
        examples_error = str(exc)
    else:
        examples_error = None
    return {
        "source": rs.source,
        "id": rid,
        "name": r.name,
        "kind": r.kind,
        "version": r.version,
        "effective": r.effective,
        "inputs": inputs,
        "outputs": outputs,
        "explain": engine.explain(rid, rs),
        "examples": examples,
        "examples_error": examples_error,
    }


class Handler(BaseHTTPRequestHandler):
    rules: Rules  # set by main()

    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write(f"{self.address_string()} {fmt % args}\n")

    def _send(self, status: int, body: bytes, ctype: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, status: int, data: Any) -> None:
        self._send(status, json.dumps(data, default=str).encode(), "application/json")

    def _rule_id(self, parts: list[str], rs: engine.RuleSet) -> str | None:
        rid = unquote(parts[2])
        if rid not in rs.texts or rs.rule(rid).is_list:
            self._json(HTTPStatus.NOT_FOUND, {"error": f"No rule '{rid}'"})
            return None
        return rid

    def do_GET(self) -> None:  # noqa: N802 - http.server naming
        parts = [p for p in urlparse(self.path).path.split("/") if p]
        try:
            if not parts:
                self._send(HTTPStatus.OK, PAGE.read_bytes(), "text/html; charset=utf-8")
            elif parts == ["api", "rules"]:
                self._json(HTTPStatus.OK, list_rules(self.rules.load()))
            elif len(parts) == 3 and parts[:2] == ["api", "rules"]:
                rs = self.rules.load()
                rid = self._rule_id(parts, rs)
                if rid:
                    self._json(HTTPStatus.OK, rule_detail(rid, rs))
            else:
                self._json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
        except Exception as exc:  # noqa: BLE001 - report to the page instead of dropping the connection
            traceback.print_exc()
            self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"{type(exc).__name__}: {exc}"})

    def do_POST(self) -> None:  # noqa: N802
        parts = [p for p in urlparse(self.path).path.split("/") if p]
        if not (len(parts) == 4 and parts[:2] == ["api", "rules"] and parts[3] == "evaluate"):
            self._json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            return
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            self._json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "Request too large"})
            return
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
            facts = body.get("facts") if isinstance(body, dict) else None
            if not isinstance(facts, dict):
                self._json(HTTPStatus.BAD_REQUEST, {"error": 'Send {"facts": {...}}'})
                return
        except json.JSONDecodeError:
            self._json(HTTPStatus.BAD_REQUEST, {"error": "Body is not JSON"})
            return
        try:
            rs = self.rules.load()
            rid = self._rule_id(parts, rs)
            if rid:
                self._json(HTTPStatus.OK, {"source": rs.source, **engine.evaluate(rid, facts, rs)})
        except Exception as exc:  # noqa: BLE001
            traceback.print_exc()
            self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"{type(exc).__name__}: {exc}"})


def main() -> None:
    p = argparse.ArgumentParser(description="Rule playground: run one rule from a web page.")
    p.add_argument("--port", type=int, default=8010)
    p.add_argument(
        "--url",
        default=os.environ.get("ONBOARD_RULES_URL", "http://127.0.0.1:8006"),
        help="rule service URL (default: $ONBOARD_RULES_URL or http://127.0.0.1:8006)",
    )
    p.add_argument(
        "--seed", action="store_true", help="use the seed rule files, not the rule service"
    )
    a = p.parse_args()
    Handler.rules = Rules(a.url, a.seed)
    server = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    where = "seed files" if a.seed else a.url
    print(f"Rule playground on http://127.0.0.1:{a.port}  (rules: {where})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
