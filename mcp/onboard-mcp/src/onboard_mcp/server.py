"""Registers the tools with the MCP SDK. Descriptions here are what Claude reads to decide
which tool to call, so they say when to use each one."""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from .config import Settings
from .tools import OnboardTools

INSTRUCTIONS = """\
Tools for reading and drafting OnBoard onboarding rules. A rule is one markdown file with a
header (id, name, kind, owner, version, uses, produces), then What It Does, Rule, Examples and
Notes. The Rule section is numbered steps in a fixed form, for example
"If annual_spend is above $20,000,000, then set path to Monitored." and
"Otherwise, set path to Automated."; a step in free English is refused with its line number.
Before writing a rule, read a similar one with get_rule and check the facts you want with
get_fact_catalog: a rule may only use facts and outcomes in the catalog, written by name. Always
validate_rule before submit_for_approval. approve_rule and reject_rule are for reviewers only:
call them only after the reviewer has said which they want (and, for approval, the effective
date). You never decide a review yourself.
"""


def build_mcp(tools: OnboardTools, settings: Settings) -> FastMCP:
    local = ["127.0.0.1:*", "localhost:*", "[::1]:*"]
    mcp = FastMCP(
        "onboard-mcp",
        instructions=INSTRUCTIONS,
        stateless_http=True,  # every POST stands alone: no session to lose behind a load balancer
        json_response=True,  # plain JSON-RPC response, no event stream
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=[*local, *settings.allowed_hosts],
            allowed_origins=["http://127.0.0.1:*", "http://localhost:*"],
        ),
    )

    @mcp.tool()
    async def list_rules(query: str | None = None, status: str | None = None, page: int = 1,
                         page_size: int = 20) -> dict[str, Any]:
        """Search and list rules. Use this to find which rule the user means.
        query matches id, name and description. status is one of draft, submitted, approved,
        rejected. Returns items (id, name, description, kind, status, current_version),
        total, page and page_size."""
        return await tools.list_rules(query, status, page, page_size)

    @mcp.tool()
    async def get_rule(rule_id: str, version: int | None = None) -> dict[str, Any]:
        """Fetch one rule by id: its full file text in `content`, status and current version.
        Pass version to read an earlier approved version. Always read a rule before changing it."""
        return await tools.get_rule(rule_id, version)

    @mcp.tool()
    async def get_fact_catalog(kind: str = "all", search: str | None = None) -> dict[str, Any]:
        """The facts a rule can use and the outcomes it can produce, with labels, types,
        allowed values and whether OnBoard collects the fact at intake. kind is all, facts or
        outcomes; search filters by name, label, alias or description. A rule may only use
        what is listed here. Never invent a fact."""
        return await tools.get_fact_catalog(kind, search)

    @mcp.tool()
    async def create_rule_draft(content: str) -> dict[str, Any]:
        """Create a new rule as a draft from the complete rule file text, written in the rule
        format (see the server instructions). The header id and name name the rule. Fails if the
        file cannot be read (the error names the line) or the id already exists (use
        update_rule_draft then). Returns the rule plus validation errors and warnings: format,
        facts and values against the catalog, overlap with other rules, missing edge cases."""
        return await tools.create_rule_draft(content)

    @mcp.tool()
    async def update_rule_draft(rule_id: str, content: str, note: str = "") -> dict[str, Any]:
        """Save the complete new text of an existing rule as a draft. Send the whole file, not
        a patch. note records what the user asked for. Only the draft's author can edit it,
        and not while it waits for review. Returns validation errors and warnings."""
        return await tools.update_rule_draft(rule_id, content, note)

    @mcp.tool()
    async def validate_rule(content: str, rule_id: str | None = None) -> dict[str, Any]:
        """Check rule text without saving it, with every check a save and a submit run: the
        file reads in the rule format (an error names the line), facts and values are in the
        catalog, no overlap with other rules or an edited read-only copy, and edge cases are
        covered. Pass rule_id when editing an existing rule. Errors block submitting;
        warnings do not, but tell the user."""
        return await tools.validate_rule(content, rule_id)

    @mcp.tool()
    async def submit_for_approval(rule_id: str, reason: str) -> dict[str, Any]:
        """Send a draft to a reviewer. Needs the author's reason for the change. Refused while
        the rule has errors. After submitting, the rule cannot be edited unless the reviewer
        sends it back. Only submit when the user says to."""
        return await tools.submit_for_approval(rule_id, reason)

    @mcp.tool()
    async def get_pending_approvals(page: int = 1, page_size: int = 20) -> dict[str, Any]:
        """The review queue: rules submitted and waiting for a reviewer."""
        return await tools.get_pending_approvals(page, page_size)

    @mcp.tool()
    async def approve_rule(rule_id: str, effective_date: str, comment: str = "") -> dict[str, Any]:
        """Reviewers only. Approve a submitted rule: it becomes the next live version.
        effective_date is YYYY-MM-DD and is required. comment is optional. Refused for authors,
        for a rule that is not submitted, for your own change, and if the checks now fail.
        Only call this when the reviewer has told you to approve."""
        return await tools.approve_rule(rule_id, effective_date, comment)

    @mcp.tool()
    async def reject_rule(rule_id: str, reason: str) -> dict[str, Any]:
        """Reviewers only. Send a submitted rule back to its author with a reason (required).
        Refused for authors, for a rule that is not submitted, and for your own change.
        Only call this when the reviewer has told you to send it back."""
        return await tools.reject_rule(rule_id, reason)

    return mcp
