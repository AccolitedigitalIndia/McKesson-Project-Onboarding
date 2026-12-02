"""The tools, as plain async methods. No MCP SDK here: server.py registers them.

Claude can read rules, draft and edit, check, and submit. Approving and sending back are
for reviewers only: the tool refuses any caller whose role is not `reviewer`, and the rule
service enforces the same rule and blocks reviewers from approving their own submissions.
Deleting and changing approved versions directly are not available.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any

from .clients import Backend
from .context import Actor
from .errors import BackendError, ToolFailure, explain

STATUSES = ("draft", "submitted", "approved", "rejected")
CATALOG_KINDS = ("all", "facts", "outcomes")
ActorProvider = Callable[[], Actor | None]


class OnboardTools:
    def __init__(self, rules: Backend, catalog: Backend, actor_provider: ActorProvider):
        self.rules, self.catalog, self._actor = rules, catalog, actor_provider

    # ---------- helpers ----------

    def _need_actor(self) -> Actor:
        actor = self._actor()
        if actor is None:
            raise ToolFailure("I do not know who is asking. The request needs an X-Actor header "
                              "(the plugin sets it from the user's settings).")
        return actor

    @staticmethod
    def _need(value: str | None, name: str) -> str:
        if not value or not value.strip():
            raise ToolFailure(f"'{name}' is required.")
        return value

    @staticmethod
    def _page(page: int, page_size: int) -> tuple[int, int]:
        if page < 1 or not 1 <= page_size <= 100:
            raise ToolFailure("page must be 1 or more and page_size between 1 and 100.")
        return page, page_size

    async def _call(self, backend: Backend, method: str, path: str, **kw: Any) -> Any:
        try:
            return await backend.request(method, path, **kw)
        except BackendError as e:
            raise ToolFailure(explain(e)) from None

    @staticmethod
    def _summary(rule: dict[str, Any]) -> dict[str, Any]:
        keys = ("id", "name", "status", "current_version", "has_draft", "review_comment")
        return {k: rule[k] for k in keys if k in rule}

    # ---------- reading ----------

    async def list_rules(self, query: str | None = None, status: str | None = None,
                         page: int = 1, page_size: int = 20) -> dict[str, Any]:
        if status is not None and status not in STATUSES:
            raise ToolFailure(f"status must be one of: {', '.join(STATUSES)}.")
        page, page_size = self._page(page, page_size)
        return await self._call(self.rules, "GET", "/rules", actor=self._actor(), params={
            "q": query or None, "status": status, "page": page, "page_size": page_size})

    async def get_rule(self, rule_id: str, version: int | None = None) -> dict[str, Any]:
        self._need(rule_id, "rule_id")
        actor = self._actor()
        if version is None:
            return await self._call(self.rules, "GET", f"/rules/{rule_id}", actor=actor)
        versions = await self._call(self.rules, "GET", f"/rules/{rule_id}/versions", actor=actor)
        for v in versions:
            if v["version_num"] == version:
                return {"id": rule_id, **v}
        have = ", ".join(str(v["version_num"]) for v in versions) or "none yet"
        raise ToolFailure(f"Rule '{rule_id}' has no version {version}. Approved versions: {have}.")

    async def get_fact_catalog(self, kind: str = "all", search: str | None = None
                               ) -> dict[str, Any]:
        if kind not in CATALOG_KINDS:
            raise ToolFailure(f"kind must be one of: {', '.join(CATALOG_KINDS)}.")
        data = await self._call(self.catalog, "GET", "/catalog", actor=self._actor())
        out: dict[str, Any] = {}
        needle = (search or "").strip().lower()

        def keep(e: dict[str, Any]) -> bool:
            if not needle:
                return True
            hay = [e.get("name", ""), e.get("label", ""), e.get("description", ""),
                   *e.get("aliases", [])]
            return any(needle in h.lower() for h in hay)

        for key in ("facts", "outcomes"):
            if kind in ("all", key):
                out[key] = [e for e in data.get(key, []) if keep(e)]
        return out

    async def get_pending_approvals(self, page: int = 1, page_size: int = 20) -> dict[str, Any]:
        page, page_size = self._page(page, page_size)
        return await self._call(self.rules, "GET", "/rules", actor=self._actor(), params={
            "status": "submitted", "page": page, "page_size": page_size})

    # ---------- writing ----------

    async def create_rule_draft(self, content: str) -> dict[str, Any]:
        self._need(content, "content")
        saved = await self._call(self.rules, "POST", "/rules", actor=self._need_actor(),
                                 body={"content": content})
        return self._saved(saved)

    async def update_rule_draft(self, rule_id: str, content: str, note: str = ""
                                ) -> dict[str, Any]:
        self._need(rule_id, "rule_id")
        self._need(content, "content")
        saved = await self._call(self.rules, "PUT", f"/rules/{rule_id}", actor=self._need_actor(),
                                 body={"content": content, "note": note})
        return self._saved(saved)

    def _saved(self, saved: dict[str, Any]) -> dict[str, Any]:
        v = saved["validation"]
        return {"rule": self._summary(saved["rule"]), "valid": v["valid"],
                "errors": v["errors"], "warnings": v["warnings"]}

    async def validate_rule(self, content: str, rule_id: str | None = None) -> dict[str, Any]:
        self._need(content, "content")
        body = {"content": content, "rule_id": rule_id}
        actor = self._actor()
        syntax = await self._call(self.rules, "POST", "/rules/validate/syntax", actor=actor,
                                  body=body)
        if not syntax["valid"]:
            return {**syntax, "note": "The file could not be read, so the conflict check was "
                                      "skipped. Fix these first."}
        conflicts = await self._call(self.rules, "POST", "/rules/validate/conflicts",
                                     actor=actor, body=body)
        errors = syntax["errors"] + conflicts["errors"]
        return {"valid": not errors, "errors": errors,
                "warnings": syntax["warnings"] + conflicts["warnings"],
                "checks_run": ["syntax", "conflicts"]}

    async def submit_for_approval(self, rule_id: str, reason: str) -> dict[str, Any]:
        self._need(rule_id, "rule_id")
        self._need(reason, "reason")
        rule = await self._call(self.rules, "POST", f"/rules/{rule_id}/submit",
                                actor=self._need_actor(), body={"reason": reason})
        return {"rule": self._summary(rule),
                "message": "Submitted. A reviewer will approve it or send it back with a reason."}

    # ---------- review (reviewers only) ----------

    def _need_reviewer(self) -> Actor:
        actor = self._need_actor()
        if actor.role != "reviewer":
            raise ToolFailure("Only a reviewer can approve or send back a change. "
                              "Ask a reviewer to do it.")
        return actor

    async def approve_change(self, rule_id: str, effective_date: str, comment: str = ""
                             ) -> dict[str, Any]:
        self._need(rule_id, "rule_id")
        self._need(effective_date, "effective_date")
        actor = self._need_reviewer()
        try:
            date.fromisoformat(effective_date)
        except ValueError:
            raise ToolFailure("effective_date must be a date in the form YYYY-MM-DD.") from None
        rule = await self._call(self.rules, "POST", f"/rules/{rule_id}/approve", actor=actor,
                                body={"effective_date": effective_date, "comment": comment})
        return {"rule": self._summary(rule),
                "message": f"Approved as version {rule.get('current_version')}, effective "
                           f"{effective_date}."}

    async def reject_change(self, rule_id: str, reason: str) -> dict[str, Any]:
        self._need(rule_id, "rule_id")
        self._need(reason, "reason")
        actor = self._need_reviewer()
        rule = await self._call(self.rules, "POST", f"/rules/{rule_id}/reject", actor=actor,
                                body={"reason": reason})
        return {"rule": self._summary(rule),
                "message": "Sent back to the author with your reason."}
