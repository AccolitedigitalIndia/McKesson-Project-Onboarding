#!/usr/bin/env python3
"""Mechanical facts about a PR, computed before the review rounds start (sree_reviews step 0.5).

Usage: python3 -I .claude/skills/sree_reviews/pr_facts.py <pr-number>

Needs the PR fetched as `pr-<n>` and `origin/dev` fetched (step 0). Read-only: git reads only.
Prints markdown: Alembic heads of the base and of the PR, the revisions the PR adds, the heads dev
would have after the merge (only the code on dev counts, not other open PRs), whether the PR's first
revision revises dev's head, and markdown files outside the diff that name a changed file.
No PR text is printed beyond file paths, revision ids and PR numbers.
"""

from __future__ import annotations

import re
import subprocess
import sys

VERSIONS = "packages/python/mckesson-onboard-db/migrations/versions/"
REV = re.compile(r"^revision\s*(?::[^=]+)?=\s*[\"']([^\"']+)", re.M)
DOWN = re.compile(r"^down_revision\s*(?::[^=]+)?=\s*(.+)$", re.M)


def run(*args: str) -> str:
    done = subprocess.run(
        args, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False
    )
    return done.stdout or ""


def revisions(ref: str) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for f in run("git", "ls-tree", "-r", "--name-only", ref, VERSIONS).split():
        if not f.endswith(".py"):
            continue
        src = run("git", "show", f"{ref}:{f}")
        r, d = REV.search(src), DOWN.search(src)
        if r and d:
            out[r.group(1)] = re.findall(r"[\"']([^\"']+)[\"']", d.group(1))
    return out


def heads(revs: dict[str, list[str]]) -> list[str]:
    parents = {p for v in revs.values() for p in v}
    return sorted(r for r in revs if r not in parents)


def added_revisions(diff: str) -> list[tuple[str, str]]:
    found, rev = [], None
    for line in diff.splitlines():
        if m := re.match(r"\+revision\s*(?::[^=]+)?=\s*[\"']([^\"']+)", line):
            rev = m.group(1)
        elif (m := re.match(r"\+down_revision\s*(?::[^=]+)?=\s*(.+)", line)) and rev:
            found.append((rev, ",".join(re.findall(r"[\"']([^\"']+)[\"']", m.group(1)))))
            rev = None
    return found


def main() -> int:
    if len(sys.argv) != 2 or not sys.argv[1].isdigit():
        print(__doc__)
        return 2
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    n = sys.argv[1]
    base, pr = revisions("origin/dev"), revisions(f"pr-{n}")
    print(f"# PR {n}: mechanical facts\n")
    print(f"- Alembic heads on origin/dev: {heads(base)}")
    print(f"- Alembic heads on pr-{n}: {heads(pr)}  (must be exactly one)")
    mine = added_revisions(run("git", "diff", f"origin/dev...pr-{n}", "--", VERSIONS))
    print(f"- Revisions the PR adds (revision <- down_revision): {mine or 'none'}")
    # What dev would hold after the merge: dev's revisions plus the ones this PR adds. Only the
    # code on dev counts; what other open PRs add is theirs to settle when they merge.
    merged = {**base, **{r: [d] for r, d in mine}}
    after = heads(merged)
    print(f"- Alembic heads on origin/dev after merging this PR: {after}  (must be exactly one)")
    dev_head = set(heads(base))
    roots = [(r, d) for r, d in mine if d not in {x for x, _ in mine}]
    for rev, parent in roots:
        if parent not in dev_head:
            print(
                f"- {rev} revises {parent}, which is not dev's head {sorted(dev_head)}: "
                "the PR is behind dev or forks the chain (Critical, check O)"
            )
    changed = [f for f in run("git", "diff", "--name-only", f"origin/dev...pr-{n}").split() if f]
    code = [f for f in changed if not f.endswith(".md") and "/tests/" not in f and "/itests/" not in f]
    docs = [f for f in run("git", "ls-tree", "-r", "--name-only", "origin/dev").split() if f.endswith(".md")]
    print("\n## Markdown files outside the diff that name a changed file (read each hit; does it still hold?)")
    hits = 0
    for doc in docs:
        if doc in changed:
            continue
        text = run("git", "show", f"origin/dev:{doc}")
        named = [f for f in code if f in text]
        if named:
            hits += 1
            print(f"- {doc}: {', '.join(named[:5])}")
    if not hits:
        print("- none")
    print("\n## Markdown files in the diff whose status line may be stale")
    for doc in (f for f in changed if f.endswith(".md")):
        head = run("git", "show", f"pr-{n}:{doc}").splitlines()[:8]
        flagged = [h.strip() for h in head if re.search(r"no code (changed|written)|not implemented|draft|design only", h, re.I)]
        if flagged:
            print(f"- {doc}: {flagged[0][:120]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
