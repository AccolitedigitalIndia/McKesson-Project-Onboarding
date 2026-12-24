#!/usr/bin/env python3
"""Mechanical facts about a PR, computed before the review rounds start (sree_reviews step 0.5).

Usage: python3 -I .claude/skills/sree_reviews/scripts/pr_facts.py <pr-number | ref> [--base <ref>]   (facts for the rounds)
       python3 -I .claude/skills/sree_reviews/scripts/pr_facts.py <pr-number> --known              (ORCHESTRATOR ONLY)

Needs the PR fetched as `pr-<n>` (or the branch/ref given) and the base (default `origin/dev`) fetched (step 0);
exits 3 with a message when either is missing. Read-only: git reads only.
Prints markdown: Alembic heads of the base and of the PR, the revisions the PR adds, the heads dev
would have after the merge (only the code on dev counts, not other open PRs), whether the PR's first
revision revises dev's head, and markdown files outside the diff that name a changed file.
Also: added revision ids Alembic refuses, the CI checks that failed or still run, markdown lines and docs/public HTML lines (CLAUDE.md included) that mention a concept the diff adds or removes (a permission or
role code, a route path, a CONSTANT, a function name), and the changed functions no test file mentions.
`--known` lists the signed-in user's earlier review comments on the PR and whether each thread is resolved
or answered; the orchestrator uses it at the merge step and never passes it to a round.
No PR text is printed beyond file paths, identifiers, revision ids and PR numbers.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys

BASE = "origin/dev"  # --base changes it
TARGET = "HEAD"  # pr-<n>, or the ref given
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
    for f in run("git", "ls-tree", "-r", "--name-only", ref, VERSIONS).splitlines():
        if not f.endswith(".py"):
            continue
        src = run("git", "show", f"{ref}:{f}")
        r, d = REV.search(src), DOWN.search(src)
        if r and d:
            out[r.group(1)] = re.findall(r"[\"']([^\"']+)[\"']", d.group(1))
    return out


def refused_ids(revs: list[str]) -> list[str]:
    """Ids Alembic raises on (`_revision_illegal_chars` in alembic/script/revision.py)."""
    return [r for r in revs if set(r) & set("@-+:")]


def print_checks(n: str) -> None:
    """The PR's CI checks that did not pass, and whether they belong to the commit under review."""
    print("\n## CI checks of the PR (a failed one: the step it covers does not pass, whatever the code looks like)")
    try:
        checks = json.loads(run("gh", "pr", "checks", n, "--json", "name,bucket,link"))
    except ValueError:
        print("- could not be read (no checks yet, or gh failed): do not assume they pass")
        return
    head = run("gh", "pr", "view", n, "--json", "headRefOid", "-q", ".headRefOid").strip()
    local = run("git", "rev-parse", TARGET).strip()
    if head != local:
        print(f"- WARNING: the checks are of {head[:8] or 'an unknown commit'}, the code under review is {local[:8]}")
    bad = [c for c in checks if c["bucket"] in ("fail", "cancel")]
    for c in bad:
        print(f"- {c['bucket']}: {c['name']} {c['link']}")
    running = sum(c["bucket"] == "pending" for c in checks)
    print(f"- {len(checks)} checks: {len(bad)} failed or cancelled, {running} still running")


def heads(revs: dict[str, list[str]]) -> list[str]:
    parents = {p for v in revs.values() for p in v}
    return sorted(r for r in revs if r not in parents)


def added_revisions(diff: str) -> list[tuple[str, list[str]]]:
    """(revision, parents) of each revision the diff adds; a merge migration has several parents."""
    found, rev = [], None
    for line in diff.splitlines():
        if m := re.match(r"\+revision\s*(?::[^=]+)?=\s*[\"']([^\"']+)", line):
            rev = m.group(1)
        elif (m := re.match(r"\+down_revision\s*(?::[^=]+)?=\s*(.+)", line)) and rev:
            found.append((rev, re.findall(r"[\"']([^\"']+)[\"']", m.group(1))))
            rev = None
    return found


SKIP_DOCS = (
    "knowledge/context/api-contract-map.md",
    "knowledge/context/ui-access-map.md",
    "knowledge/context/env-parity.md",
    "knowledge/context/db-schema-snapshot.md",
    "knowledge/context/known-gaps.md",
    "knowledge/context/access-matrix.md",
    ".claude/skills/",
)
FILE_EXT = (".py", ".ts", ".tsx", ".js", ".json", ".md", ".yaml", ".yml", ".sql", ".txt", ".css", ".html")
TEST_PATHS = (
    ":(glob)**/tests/**",
    ":(glob)**/itests/**",
    ":(glob)**/test_*.py",
    ":(glob)**/*.test.ts",
    ":(glob)**/*.test.tsx",
)


def changed_lines(_n: str) -> tuple[list[str], list[str]]:
    """Added and removed lines of the non-markdown, non-test, non-generated source in the diff."""
    diff = run(
        "git", "diff", f"{BASE}...{TARGET}", "-U0", "--", ".",
        ":(exclude)*.md", ":(exclude)**/tests/**", ":(exclude)**/itests/**",
    )  # fmt: skip
    plus = [x[1:] for x in diff.splitlines() if x.startswith("+") and not x.startswith("+++")]
    minus = [x[1:] for x in diff.splitlines() if x.startswith("-") and not x.startswith("---")]
    return plus, minus


def concepts(lines: list[str]) -> set[str]:
    """Identifiers a document may describe: quoted codes (permission, role), route paths, CONSTANTS."""
    found: set[str] = set()
    for line in lines:
        for m in re.finditer(r"[\"']([a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+)[\"']", line):
            if not m.group(1).endswith(FILE_EXT) and len(m.group(1)) >= 8:
                found.add(m.group(1))
        for m in re.finditer(r"[\"'](/[a-z][a-z0-9_{}/-]{4,})[\"']", line):
            if "tests" not in m.group(1):
                found.add(m.group(1))
        for m in re.finditer(r"\b[A-Z][A-Z0-9]*_[A-Z0-9_]{3,}\b", line):
            found.add(m.group(0))
    return found


def defined(lines: list[str]) -> set[str]:
    out = set()
    for line in lines:
        if m := re.match(r"\s*(?:async\s+)?(?:def|class)\s+([A-Za-z_][A-Za-z0-9_]{6,})", line):
            out.add(m.group(1))
    return out


def concept_hits(n: str, ids: set[str], changed: list[str], top: int = 30) -> None:
    """Markdown lines that mention the diff's concepts, best first. A line that names several of
    them ranks above one that names a single one; identifiers found on more than 40 lines are too
    generic to mean anything (`DATABASE_URL`) and are dropped."""
    print(
        "\n## Markdown lines that mention a concept this diff adds or removes "
        "(CLAUDE.md and the published pages of docs/public included; does each still hold?)"
    )
    rows: list[tuple[str, int, str, set[str]]] = []
    for chunk in [sorted(ids)[i : i + 60] for i in range(0, len(ids), 60)]:
        args = ["git", "grep", "-n", "-I", "-F"]
        for ident in chunk:
            args += ["-e", ident]
        # the published pages (docs/public/**/*.html) are the project's shared understanding: searched like the markdown
        for line in run(*args, BASE, "--", "*.md", "docs/public/**/*.html").splitlines():
            _, _, rest = line.partition(":")
            path, _, rest = rest.partition(":")
            num, _, text = rest.partition(":")
            if path.startswith(SKIP_DOCS) or not num.isdigit():  # a doc the PR edits is searched too: the stale sentence is often outside its hunks
                continue
            rows.append((path, int(num), text, {i for i in chunk if i in text}))
    freq: dict[str, int] = {}
    for _, _, _, hit in rows:
        for ident in hit:
            freq[ident] = freq.get(ident, 0) + 1
    generic = {i for i, c in freq.items() if c > 40}
    scored = []
    for path, num, text, hit in rows:
        hit = hit - generic
        if hit:
            # rare identifiers count more; every CLAUDE.md hit is listed first (the standard every round reads)
            weight = sum(1.0 / freq[i] for i in hit)
            scored.append((weight, path, num, text, hit))
    scored.sort(key=lambda r: (r[1] != "CLAUDE.md", -r[0], r[1], r[2]))  # CLAUDE.md first, all of it
    for _, path, num, text, hit in scored[:top]:
        first = min(text.find(i) for i in hit)
        window = text[max(0, first - 90) : first + 150].strip()
        print(f"- {path}:{num} [{', '.join(sorted(hit)[:3])}] ...{window}")
    if not scored:
        print("- none")
    elif len(scored) > top:
        print(f"- ... and {len(scored) - top} more lines (generic identifiers dropped: {sorted(generic)[:6]})")


def untested(n: str, names: set[str]) -> None:
    print("\n## Functions and classes the diff adds or changes that no test file mentions (is the behaviour tested another way?)")
    names = {x for x in names if not x.startswith("test_")}
    mentioned: set[str] = set()
    ordered = sorted(names)
    for chunk in [ordered[i : i + 50] for i in range(0, len(ordered), 50)]:
        out = run("git", "grep", "-h", "-o", "-w", "-I", "-E", "|".join(chunk), TARGET, "--", *TEST_PATHS)
        mentioned.update(out.split())
    missing = [x for x in ordered if x not in mentioned]
    print("- " + ", ".join(missing) if missing else "- none")


def earlier_reviews(n: str) -> None:
    print(f"# PR {n}: earlier review comments of the signed-in user (ORCHESTRATOR ONLY: never pass to a round)\n")
    me = run("gh", "api", "user", "-q", ".login").strip()
    repo = run("gh", "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner").strip()
    owner, _, name = repo.partition("/")
    query = (
        "query($o:String!,$r:String!,$n:Int!,$c:String){repository(owner:$o,name:$r){pullRequest(number:$n){"
        "reviewThreads(first:100,after:$c){pageInfo{hasNextPage endCursor} "
        "nodes{isResolved path line comments(first:20){nodes{author{login} body}}}}}}}"
    )
    nodes: list[dict] = []
    cursor = ""
    for _ in range(20):  # 2000 threads at most
        extra = ["-f", f"c={cursor}"] if cursor else []
        raw = run("gh", "api", "graphql", "-f", f"query={query}", "-f", f"o={owner}", "-f", f"r={name}", "-F", f"n={n}", *extra)
        try:
            page = json.loads(raw)["data"]["repository"]["pullRequest"]["reviewThreads"]
            nodes += page["nodes"]
        except (ValueError, KeyError, TypeError):
            print("- could not read the threads (say so; the merge step then has no known list)")
            return
        if not page["pageInfo"]["hasNextPage"]:
            break
        cursor = page["pageInfo"]["endCursor"]

    def login(c: dict) -> str:
        return ((c.get("author") or {}).get("login")) or ""  # a deleted user has no author

    mine = [t for t in nodes if t["comments"]["nodes"] and login(t["comments"]["nodes"][0]) == me]
    if not mine:
        print("- none")
    for t in mine:
        first = t["comments"]["nodes"][0]["body"].splitlines()[0][:150]
        replies = [login(c) for c in t["comments"]["nodes"][1:]]
        state = "resolved" if t["isResolved"] else "open"
        answered = "answered" if any(r == me for r in replies) else ("replied by others" if replies else "no reply")
        print(f"- {t['path']}:{t['line']} [{state}, {answered}] {first}")


AREAS = (
    ("services", ("services/",)),
    ("apps-and-ui", ("apps/", "packages/js/")),
    ("db-infra-docs-tooling", ()),  # everything else: packages/python, infra, knowledge, docs, .claude, .github
)
SHARD_OVER = 25  # a diff with more changed files than this is read by area (SKILL.md step 6)


def print_areas(changed: list[str]) -> None:
    print(f"\n## Changed files: {len(changed)} (more than {SHARD_OVER}: shard the rounds by area, step 6)")
    placed: dict[str, list[str]] = {name: [] for name, _ in AREAS}
    for f in changed:
        for name, prefixes in AREAS:
            if prefixes and f.startswith(prefixes):
                placed[name].append(f)
                break
        else:
            placed["db-infra-docs-tooling"].append(f)
    mode = "sharded" if len(changed) > SHARD_OVER else "single area"
    print(f"- mode: {mode}")
    for name, files in placed.items():
        if files:
            print(f"- area {name}: {len(files)} files")
            if mode == "sharded":
                for f in files:
                    print(f"  - {f}")


def main() -> int:
    global BASE, TARGET
    argv = sys.argv[1:]
    if "--base" in argv:
        i = argv.index("--base")
        if i + 1 >= len(argv):
            print(__doc__)
            return 2
        BASE = argv[i + 1]
        del argv[i : i + 2]
    args = [a for a in argv if a != "--known"]
    if len(args) != 1:
        print(__doc__)
        return 2
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    n = args[0]
    if "--known" in argv:
        if not n.isdigit():
            print("--known needs a PR number")
            return 2
        earlier_reviews(n)
        return 0
    TARGET = f"pr-{n}" if n.isdigit() else n
    missing = [r for r in (BASE, TARGET) if not run("git", "rev-parse", "--verify", "--quiet", f"{r}^{{commit}}").strip()]
    if missing:
        print(f"ERROR: not fetched: {', '.join(missing)} (step 0: git fetch origin dev and git fetch origin pull/<n>/head:pr-<n>)")
        return 3
    base, pr = revisions(BASE), revisions(TARGET)
    print(f"# PR {n}: mechanical facts\n")
    print(f"- Alembic heads on {BASE}: {heads(base)}")
    print(f"- Alembic heads on {TARGET}: {heads(pr)}  (the branch's own chain, which may be behind {BASE}; judge by the merge line below)")
    mine = added_revisions(run("git", "diff", f"{BASE}...{TARGET}", "--", VERSIONS))
    print(f"- Revisions the PR adds (revision <- down_revision): {mine or 'none'}")
    for rev in refused_ids([r for r, _ in mine]):
        print(f"- {rev}: Alembic refuses this id (no '-', '@', '+' or ':'), so every migration command fails (Critical, check O)")
    # What dev would hold after the merge: dev's revisions plus the ones this PR adds. Only the
    # code on dev counts; what other open PRs add is theirs to settle when they merge.
    merged = {**base, **dict(mine)}
    after = heads(merged)
    print(f"- Alembic heads on {BASE} after merging this PR: {after}  (must be exactly one)")
    dev_head = set(heads(base))
    added = {x for x, _ in mine}
    roots = [(r, d) for r, ds in mine for d in ds if d not in added]
    for rev, parent in roots:
        if parent not in dev_head:
            print(
                f"- {rev} revises {parent}, which is not dev's head {sorted(dev_head)}: "
                "the PR is behind dev or forks the chain (Critical, check O)"
            )
    changed = [f for f in run("git", "diff", "--name-only", f"{BASE}...{TARGET}").splitlines() if f]
    if n.isdigit():
        print_checks(n)
    print_areas(changed)
    code = [f for f in changed if not f.endswith(".md") and "/tests/" not in f and "/itests/" not in f]
    docs = [f for f in run("git", "ls-tree", "-r", "--name-only", BASE).splitlines() if f.endswith(".md")]
    print("\n## Markdown files outside the diff that name a changed file (read each hit; does it still hold?)")
    hits = 0
    for doc in docs:
        if doc in changed:
            continue
        text = run("git", "show", f"{BASE}:{doc}")
        named = [f for f in code if f in text]
        if named:
            hits += 1
            print(f"- {doc}: {', '.join(named[:5])}")
    if not hits:
        print("- none")
    plus, minus = changed_lines(n)
    concept_hits(n, concepts(plus) | concepts(minus), changed)
    untested(n, defined(plus) | defined(minus))
    print("\n## Markdown files in the diff whose status line may be stale")
    for doc in (f for f in changed if f.endswith(".md")):
        head = run("git", "show", f"{TARGET}:{doc}").splitlines()[:8]
        flagged = [h.strip() for h in head if re.search(r"no code (changed|written)|not implemented|draft|design only", h, re.I)]
        if flagged:
            print(f"- {doc}: {flagged[0][:120]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
