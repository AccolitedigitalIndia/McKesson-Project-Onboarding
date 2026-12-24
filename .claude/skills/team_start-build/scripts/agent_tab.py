"""Open an agent of team_start-build in its own VS Code tab, and wait for its report.

  agent_tab.py mode                          prints "tabs" when this session runs in VS Code, else "background"
  agent_tab.py open <brief.md> [--dry-run]   opens a Claude Code tab with the prompt typed in (not sent)
  agent_tab.py wait <report.md> [--start-minutes 10] [--hours 6]

The link only pre-fills the prompt: the developer presses Enter in the tab. `wait` reads the first line of the
report ("Status: <word>"). Exit codes of `wait`: 0 finished, 3 never started, 4 still running at the time limit.
Standard library only.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import quote

LINK = "vscode://anthropic.claude-code/open?prompt="
FINAL = {"done", "needs-info", "needs-other-paths", "checks-failed", "environment-problem", "stopped"}


def mode() -> str:
    in_extension = os.environ.get("CLAUDE_CODE_ENTRYPOINT") == "claude-vscode"
    in_terminal = os.environ.get("TERM_PROGRAM") == "vscode"
    return "tabs" if in_extension or in_terminal else "background"


def link_for(brief: Path) -> str:
    name = brief.name.removesuffix(".brief.md")
    prompt = f"You are the agent {name}. Read {brief.as_posix()} and do exactly what it says."
    return LINK + quote(prompt, safe="")


def open_link(link: str) -> None:
    if sys.platform == "win32":
        os.startfile(link)
    else:
        subprocess.run(["open" if sys.platform == "darwin" else "xdg-open", link], check=True)


def status_of(report: Path) -> str | None:
    """The word after "Status:" on line 1, or None while there is no readable report."""
    try:
        lines = report.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeDecodeError):  # not there yet, or being written right now
        return None
    if not lines or not lines[0].startswith("Status:"):
        return None
    words = lines[0].removeprefix("Status:").split()
    return words[0].strip("`*.,").lower() if words else None


def wait(report: Path, start_minutes: float, hours: float) -> int:
    began = time.monotonic()
    started = False  # one unreadable moment later on does not mean "never started"
    while True:
        status = status_of(report)
        started = started or status is not None
        if status in FINAL:
            print(f"{report.name}: {status}")
            return 0
        elapsed = time.monotonic() - began
        if not started and elapsed > start_minutes * 60:
            print(f"{report.name}: not started (was Enter pressed in the tab?)")
            return 3
        if elapsed > hours * 3600:
            print(f"{report.name}: still running at the time limit")
            return 4
        time.sleep(5)


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("mode")
    opener = commands.add_parser("open")
    opener.add_argument("brief", type=Path)
    opener.add_argument("--dry-run", action="store_true")
    waiter = commands.add_parser("wait")
    waiter.add_argument("report", type=Path)
    waiter.add_argument("--start-minutes", type=float, default=10)
    waiter.add_argument("--hours", type=float, default=6)
    args = parser.parse_args()

    if args.command == "mode":
        print(mode())
        return 0
    if args.command == "wait":
        return wait(args.report, args.start_minutes, args.hours)
    brief = args.brief.resolve()
    if not brief.is_file() or not brief.name.endswith(".brief.md"):
        print(f"not a brief file (<agent>.brief.md): {brief}", file=sys.stderr)
        return 2
    report = brief.with_name(brief.name.removesuffix(".brief.md") + ".report.md")
    if report.exists():  # `wait` would take the old result for the new agent's
        print(f"a report of an earlier agent exists, use a new agent name: {report}", file=sys.stderr)
        return 2
    link = link_for(brief)
    if not args.dry_run:
        open_link(link)
    print(link)
    return 0


if __name__ == "__main__":
    sys.exit(main())
