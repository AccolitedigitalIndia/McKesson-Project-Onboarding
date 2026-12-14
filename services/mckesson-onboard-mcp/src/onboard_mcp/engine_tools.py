"""Rule-engine tools: run the rules the rule service stores against case facts, and check a rule
against its own Examples table.

The engine itself lives in rule-engine/ (package `live`). This module only registers its
functions as MCP tools. The engine is blocking (it calls the rule service and CEL), so each call runs
in a worker thread. It reads the rules from the rule service on every call and says so when it has to
fall back to the seed files.

Where the engine code is found: <repo>/rule-engine, a fixed path next to this package. It is NOT
configurable (no environment variable puts a directory on sys.path), and the tools are registered
only with ENVIRONMENT=local and only when that directory exists in the checkout: a deployed image
does not carry the engine, so there these tools are not offered. Making the engine an installable
package is the way to offer them deployed (see services/mckesson-onboard-mcp/README.md).

The engine reads the rules from onboard-rules with this server's own service key and the uid of the
person asking (X-Service-Token, X-Actor-Uid), like every other call.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from typing import Any

from mckesson_logging import get_logger
from mcp.server.fastmcp import FastMCP

from .config import Settings
from .context import current_actor
from .tools import MAX_CONTENT_BYTES, limit_payload, limit_text

log = get_logger(__name__)


def _engine_dir() -> Path | None:
    """The checkout's rule-engine folder, or None when this file is not inside a checkout.

    In the container image the code sits at /app/src, too shallow for the checkout depth.
    """
    parents = Path(__file__).resolve().parents
    return parents[4] / "rule-engine" if len(parents) > 4 else None


ENGINE_DIR = _engine_dir()  # fixed: never from the environment


def engine_available(settings: Settings) -> bool:
    """The engine tools are offered only locally, from the checkout's own rule-engine folder."""
    return settings.is_local and ENGINE_DIR is not None and ENGINE_DIR.is_dir()


def _engine() -> Any:
    """Import the engine on first use, so the other tools still work if it is not installed."""
    assert ENGINE_DIR is not None  # engine_available() gates every caller
    if str(ENGINE_DIR) not in sys.path:
        sys.path.insert(0, str(ENGINE_DIR))
    from live import engine

    return engine


def register_engine_tools(mcp: FastMCP, settings: Settings) -> None:
    if not engine_available(settings):
        log.warning("engine_tools_not_registered", local=settings.is_local)
        return
    url = settings.rule_service_url

    def load() -> tuple[Any, Any]:
        e = _engine()
        actor = current_actor()
        headers = {
            "X-Service-Token": settings.service_key,
            "X-Actor-Uid": str(actor.uid if actor else settings.default_actor or ""),
        }
        return e, e.RuleSet.load(url, headers)

    def unknown(rid: str, rs: Any) -> dict[str, Any] | None:
        if rid in rs.texts:
            return None
        return {"error": f"No rule '{rid}'. Rules: {', '.join(rs.runnable_ids())}"}

    def trial(e: Any, rs: Any, markdown: str) -> tuple[str, Any] | dict[str, Any]:
        """A rule set where pasted text stands in for (or is added to) the stored rules. Not saved."""
        from onboard_rules.domain.format import ParseError, parse_rule

        try:
            rule = parse_rule(markdown)
        except ParseError as exc:
            return {"verdict": "cannot_run", "status": "cannot_run", "reason": str(exc)}
        source = f"pasted text, not saved (lists from: {rs.source})"
        return rule.id, e.RuleSet({**rs.texts, rule.id: markdown}, source, rs.catalog)

    @mcp.tool()
    async def list_runnable_rules() -> dict[str, Any]:
        """Every rule with its kind, version, the facts it reads and the outcomes it produces, and
        whether the rule engine can run it (and why not). Use this to see what can be evaluated or
        verified. For searching rules by name or status, use list_rules."""

        def run() -> dict[str, Any]:
            e, rs = load()
            rows = []
            for rid in rs.texts:
                r = rs.rule(rid)
                if r.is_list:
                    rows.append(
                        {
                            "id": rid,
                            "name": r.name,
                            "kind": "list",
                            "version": r.version,
                            "columns": r.columns,
                        }
                    )
                    continue
                ex = e.explain(rid, rs)
                rows.append(
                    {
                        "id": rid,
                        "name": r.name,
                        "kind": r.kind,
                        "version": r.version,
                        "effective": r.effective,
                        "uses": r.uses,
                        "produces": r.produces,
                        "runnable": ex["runnable"],
                        "reason_not_runnable": ex.get("reason"),
                    }
                )
            return {"source": rs.source, "rules": rows}

        return await asyncio.to_thread(run)

    @mcp.tool()
    async def explain_rule(rule_id: str) -> dict[str, Any]:
        """How the engine reads each plain-English statement of a rule (its CEL condition and what it
        sets), or why it cannot run the rule."""
        limit_text(rule_id, "rule_id")

        def run() -> dict[str, Any]:
            e, rs = load()
            return unknown(rule_id, rs) or {"source": rs.source, **e.explain(rule_id, rs)}

        return await asyncio.to_thread(run)

    @mcp.tool()
    async def evaluate_rule(rule_id: str, facts: dict[str, Any]) -> dict[str, Any]:
        """Decide one stored rule for a case. facts maps a fact name or label to a value as the user
        said it, e.g. {"annual_spend": "$21,000,001", "health_system": "No"}; get_fact_catalog gives the
        names and allowed values. The result has the outcome, the statement that decided it
        (decided_by), and `status`: decided | decided_without_all_facts (a missing fact could change
        the answer) | no_statement_applied | needs_facts | cannot_run | bad_facts."""
        limit_text(rule_id, "rule_id")
        limit_payload(facts, "facts")

        def run() -> dict[str, Any]:
            e, rs = load()
            return unknown(rule_id, rs) or {"source": rs.source, **e.evaluate(rule_id, facts, rs)}

        return await asyncio.to_thread(run)

    @mcp.tool()
    async def evaluate_rule_text(rule_markdown: str, facts: dict[str, Any]) -> dict[str, Any]:
        """Decide a case with pasted rule markdown, without saving it. Also reports whether the rule
        verifies against its own examples."""
        limit_text(rule_markdown, "rule_markdown", MAX_CONTENT_BYTES)
        limit_payload(facts, "facts")

        def run() -> dict[str, Any]:
            e, rs = load()
            t = trial(e, rs, rule_markdown)
            if isinstance(t, dict):
                return t
            v = e.verify(t[0], t[1])
            return {
                "source": t[1].source,
                "verification": {k: v.get(k) for k in ("verdict", "summary", "reason") if v.get(k)},
                **e.evaluate(t[0], facts, t[1]),
            }

        return await asyncio.to_thread(run)

    @mcp.tool()
    async def evaluate_case_all_rules(facts: dict[str, Any]) -> dict[str, Any]:
        """Run a case through every rule, in dependency order: a rule's outcome feeds the rules that
        use it (controlled-substance limits feed DEA registration)."""
        limit_payload(facts, "facts")

        def run() -> dict[str, Any]:
            e, rs = load()
            return e.evaluate_case(facts, rs)

        return await asyncio.to_thread(run)

    @mcp.tool()
    async def verify_rule(rule_id: str = "all") -> dict[str, Any]:
        """Check that a stored rule works: its Examples rows are extracted as test cases, each is run
        through the engine and compared with the row. Verdict: verified | failed | cannot_run. `all`
        checks every rule and returns one line per rule; a rule id returns the full detail."""
        limit_text(rule_id, "rule_id")

        def run() -> dict[str, Any]:
            e, rs = load()
            if rule_id != "all":
                return unknown(rule_id, rs) or e.verify(rule_id, rs)
            runs = [e.verify(r, rs) for r in rs.runnable_ids()]
            return {
                "source": rs.source,
                "verified": sum(v["verdict"] == "verified" for v in runs),
                "total": len(runs),
                "rules": [
                    {
                        "rule_id": v["rule_id"],
                        "verdict": v["verdict"],
                        "summary": v.get("summary") or v.get("reason"),
                        "untested_statements": v.get("untested_statements", []),
                        "failures": [x for x in v.get("examples", []) if not x["pass"]],
                    }
                    for v in runs
                ],
            }

        return await asyncio.to_thread(run)

    @mcp.tool()
    async def verify_rule_text(rule_markdown: str) -> dict[str, Any]:
        """Check that pasted rule markdown works, without saving it: same check as verify_rule, for a
        draft the user is writing. Returns the verdict, how each statement was read, and each
        example's result."""
        limit_text(rule_markdown, "rule_markdown", MAX_CONTENT_BYTES)

        def run() -> dict[str, Any]:
            e, rs = load()
            t = trial(e, rs, rule_markdown)
            return t if isinstance(t, dict) else e.verify(t[0], t[1])

        return await asyncio.to_thread(run)
