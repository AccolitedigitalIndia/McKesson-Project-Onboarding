"""Which pages of docs/public does the current branch's change touch? (read-only)

    python -I .claude/skills/sree_upd_docs/scripts/docs_impact.py [--base origin/dev]

Compares the working tree with the merge base of the current branch and ``--base`` (so commits and
uncommitted edits both count, and what dev gained since is not mixed in). From the changed files
(never docs/public itself) it takes the things a page can name: tables and columns, route paths,
error codes, log events, constants, revisions, file paths. Each is searched in every page of
docs/public. The report says, per page, which REMOVED things it still names (probably stale) and
which ADDED things it names (maybe to be updated), then the added things no page names at all.

It decides nothing: the skill reads each page and decides the edit. Nothing is written.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

PUBLIC = Path("docs/public")
SKIP_PREFIXES = ("docs/public/", ".claude/", "docs/TODO/", "knowledge/context/", ".github/")
MIN_LEN = 6  # shorter names match too much of a page

PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "column",
        re.compile(
            r"(?:ADD|DROP)\s+COLUMN\s+(?:IF\s+(?:NOT\s+)?EXISTS\s+)?([a-z_][a-z0-9_]*)", re.I
        ),
    ),
    (
        "table",
        re.compile(
            r"(?:CREATE|DROP)\s+TABLE\s+(?:IF\s+(?:NOT\s+)?EXISTS\s+)?([a-z_]+\.[a-z_][a-z0-9_]*)",
            re.I,
        ),
    ),
    ("route", re.compile(r"""@\w+\.(?:get|post|put|patch|delete)\(\s*["']([^"']+)["']""")),
    ("error code", re.compile(r"""ApiError\(\s*\d+\s*,\s*["']([a-z][a-z0-9_]+)["']""")),
    (
        "log event",
        re.compile(
            r"""log\.(?:debug|info|warning|error|exception)\(\s*["']([a-z]+(?:_[a-z]+)+)["']"""
        ),
    ),
    ("constant", re.compile(r"^\s*([A-Z][A-Z0-9_]{5,})\s*(?::[^=]+)?=", re.M)),
    ("revision", re.compile(r"""^revision\s*=\s*["']([A-Za-z0-9_]+)["']""", re.M)),
    ("setting", re.compile(r"""["']((?:[a-z]+_){2,}[a-z]+)["']""")),
]


def git(*args: str) -> str:
    out = subprocess.run(["git", *args], capture_output=True, text=True, encoding="utf-8")
    if out.returncode != 0:
        sys.exit(f"git {' '.join(args)} failed: {out.stderr.strip()}")
    return out.stdout


def short_path(path: str) -> str | None:
    """The form a page writes a file in: ``runtime/intake.py``, the last two parts."""
    parts = path.split("/")
    if not path.endswith((".py", ".sql", ".ts", ".tsx")) or len(parts) < 2:
        return None
    return "/".join(parts[-2:])


def concepts(diff: str) -> tuple[dict[str, str], dict[str, str]]:
    """(added, removed): thing -> kind, from the lines the diff adds and removes."""
    added: dict[str, str] = {}
    removed: dict[str, str] = {}
    for line in diff.splitlines():
        if line.startswith(("+++", "---")) or line[:1] not in "+-":
            continue
        target = added if line[0] == "+" else removed
        body = line[1:]
        for kind, pattern in PATTERNS:
            for found in pattern.findall(body):
                if len(found) >= MIN_LEN:
                    target.setdefault(found, kind)
    for name in set(added) & set(removed):  # on both sides: moved or reworded, not added or removed
        del added[name], removed[name]
    return added, removed


def pages(ref: str | None = None) -> dict[str, str]:
    """The pages of docs/public: from the working tree, or as they are at ``ref`` (a PR under
    review: its own version of the pages, not the checkout's)."""
    found: dict[str, str] = {}
    if ref:
        for name in git("ls-tree", "-r", "--name-only", ref, "--", PUBLIC.as_posix()).splitlines():
            if name.endswith((".html", ".md")):
                found[name] = git("show", f"{ref}:{name}")
        return found
    for path in sorted(PUBLIC.rglob("*")):
        if path.suffix in {".html", ".md"} and path.is_file():
            found[path.as_posix()] = path.read_text(encoding="utf-8", errors="replace")
    return found


def where(text: str, needle: str) -> list[int]:
    return [i + 1 for i, line in enumerate(text.splitlines()) if needle in line]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="origin/dev")
    ap.add_argument(
        "--head",
        help="compare with this commit, not the working tree (a merged PR: its squash commit)",
    )
    ap.add_argument(
        "--docs-ref",
        help="read the pages as they are at this ref, not in the working tree (a PR under review)",
    )
    args = ap.parse_args()
    base, head = args.base, args.head
    base_commit = git("merge-base", base, head or "HEAD").strip()
    target = [head] if head else []
    names = [
        n
        for n in git("diff", "--name-only", base_commit, *target).splitlines()
        if n and not n.startswith(SKIP_PREFIXES)
    ]
    branch = head or git("rev-parse", "--abbrev-ref", "HEAD").strip()
    print(
        f"branch {branch} against {base} (merge base {base_commit[:8]}): "
        f"{len(names)} files outside the docs"
    )
    if not names:
        print("nothing outside docs/public changed: no page is made stale by this branch")
        return
    diff = git("diff", "-U0", base_commit, *target, "--", *names)
    added, removed = concepts(diff)
    for n in names:
        short = short_path(n)
        if short:
            added.setdefault(short, "file")  # a page naming a changed file may describe it
    docs = pages(args.docs_ref)
    hits_removed: dict[str, list[str]] = defaultdict(list)
    hits_added: dict[str, list[str]] = defaultdict(list)
    named_anywhere: set[str] = set()
    for page, text in docs.items():
        for thing, kind in removed.items():
            lines = where(text, thing)
            if lines:
                hits_removed[page].append(f"{kind} {thing} (line {', '.join(map(str, lines[:4]))})")
        for thing, kind in added.items():
            lines = where(text, thing)
            if lines:
                named_anywhere.add(thing)
                hits_added[page].append(f"{kind} {thing} (line {', '.join(map(str, lines[:4]))})")
    print("\n== pages that still name something the branch REMOVED (probably stale) ==")
    for page in sorted(hits_removed):
        print(page)
        for h in hits_removed[page]:
            print("   -", h)
    if not hits_removed:
        print("none")
    print("\n== pages that name something the branch ADDED or CHANGED (check them) ==")
    for page in sorted(hits_added):
        print(page)
        for h in hits_added[page][:12]:
            print("   -", h)
        if len(hits_added[page]) > 12:
            print(f"   - ... {len(hits_added[page]) - 12} more")
    if not hits_added:
        print("none")
    schema_pages = {
        k: v for k, v in docs.items() if "4.Database_And_Models" in k and k.endswith(".html")
    }
    print("\n== the data model pages: columns and tables the branch ADDED that they do not name ==")
    missing = [
        f"{kind} {thing}: not in {page}"
        for thing, kind in sorted(added.items())
        if kind in {"column", "table"}
        for page, text in schema_pages.items()
        if thing.split(".")[-1] not in text
    ]
    print("\n".join(f"   - {m}" for m in missing) or "none")
    print("   (also check the columns the branch DROPPED: listed above under REMOVED)")
    new = sorted(t for t, k in added.items() if t not in named_anywhere and k != "file")
    print("\n== things the branch ADDED that no page names (new: does a page need a line?) ==")
    print("\n".join(f"   - {added[t]} {t}" for t in new[:60]) or "none")
    if len(new) > 60:
        print(f"   ... {len(new) - 60} more")
    print("\n== changed areas (to pick pages by topic, not only by name) ==")
    areas = sorted({"/".join(n.split("/")[:2]) for n in names})
    print("\n".join(f"   - {a}" for a in areas))


if __name__ == "__main__":
    main()
