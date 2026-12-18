"""A fake runner for the ingest tests: ``POST /events`` answers from a script."""

from __future__ import annotations

import json

import httpx


class Runner:
    """A fake POST /events: answers from a script, then 202 (200 for a key it has seen)."""

    def __init__(self, *answers: httpx.Response | Exception) -> None:
        self.answers = list(answers)
        self.requests: list[httpx.Request] = []
        self.seen: set[str] = set()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.answers:
            answer = self.answers.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer
        key = json.loads(request.content)["dedupe_key"]
        duplicate = key in self.seen
        self.seen.add(key)
        return httpx.Response(200 if duplicate else 202, json={"status": "accepted"})


def error(status: int, code: str | None = None) -> httpx.Response:
    body = {"error": {"code": code, "message": "m", "reference": "r"}} if code else {"detail": "x"}
    return httpx.Response(status, json=body)
