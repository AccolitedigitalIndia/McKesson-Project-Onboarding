#!/usr/bin/env python3
"""Check a review payload before it is posted (sree_reviews step 7), so GitHub's 422 never has to guess which comment is wrong.

Usage: python3 -I .claude/skills/sree_reviews/scripts/validate_payload.py <payload.json> <base-ref> <head-ref> [--fix]

Checks: `commit_id` is 40 hex characters and equals the head ref's commit; `event` is REQUEST_CHANGES, COMMENT or APPROVE; every
comment has a path, a line and a non-empty body, and `path:line` lies on the right side of a hunk of `git diff <base>...<head>` (an added
or context line: the only lines GitHub accepts). Exit 0 when valid, 1 otherwise. With `--fix` an invalid comment is moved into the review
body as a numbered item and the file is rewritten (then it exits 0 when nothing else is wrong). Read-only on the repo.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys

HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@")


def git(*args: str) -> str:
    done = subprocess.run(["git", *args], capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    return done.stdout or ""


def diff_lines(base: str, head: str) -> dict[str, set[int]]:
    """Right-side line numbers inside the hunks of the PR diff, by file."""
    out: dict[str, set[int]] = {}
    path = ""
    for line in git(
        "diff", "--no-color", "--no-ext-diff", "--src-prefix=a/", "--dst-prefix=b/", "--unified=3", f"{base}...{head}"
    ).splitlines():
        if line.startswith("+++ b/"):
            path = line[6:]
            out.setdefault(path, set())
        elif m := HUNK.match(line):
            start, count = int(m.group(1)), int(m.group(2) if m.group(2) is not None else 1)
            out.setdefault(path, set()).update(range(start, start + count))
    return out


def check(payload: dict, base: str, head: str) -> tuple[list[str], list[dict]]:
    problems: list[str] = []
    bad: list[dict] = []
    sha = str(payload.get("commit_id", ""))
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        problems.append("commit_id is not a 40-character sha")
    elif sha != git("rev-parse", head).strip():
        problems.append("commit_id is not the head ref's commit (the PR moved, or a made-up sha)")
    if payload.get("event") not in {"REQUEST_CHANGES", "COMMENT", "APPROVE"}:
        problems.append("event must be REQUEST_CHANGES, COMMENT or APPROVE")
    lines = diff_lines(base, head)
    for c in payload.get("comments", []):
        why = ""
        if not (c.get("path") and isinstance(c.get("line"), int) and str(c.get("body", "")).strip()):
            why = "path, line or body missing"
        elif c["line"] not in lines.get(c["path"], set()):
            why = "line is not inside a diff hunk of the file"
        if why:
            bad.append({**c, "why": why})
    return problems, bad


def main() -> int:
    args = [a for a in sys.argv[1:] if a != "--fix"]
    if len(args) != 3:
        print(__doc__)
        return 2
    payload_path, base, head = args
    with open(payload_path, encoding="utf-8") as f:
        payload = json.load(f)
    problems, bad = check(payload, base, head)
    for p in problems:
        print(f"PROBLEM: {p}")
    for c in bad:
        print(f"BAD COMMENT: {c.get('path')}:{c.get('line')}: {c['why']}")
    if "--fix" in sys.argv and bad:
        body = str(payload.get("body", "")).rstrip()
        extra = "\n".join(f"{i}. **{c.get('path')}:{c.get('line')}**\n{c.get('body')}" for i, c in enumerate(bad, 1))
        payload["body"] = f"{body}\n\nNot anchored (not on a changed line):\n\n{extra}\n"
        payload["comments"] = [c for c in payload["comments"] if c not in [{k: v for k, v in b.items() if k != "why"} for b in bad]]
        with open(payload_path, "w", encoding="utf-8") as f:
            json.dump(payload, f)
        print(f"WARNING: moved {len(bad)} of {len(bad) + len(payload['comments'])} inline comment(s) into the review body (not on a changed line)")
        bad = []
    if problems or bad:
        return 1
    print(f"ok: {len(payload.get('comments', []))} comments anchored")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
