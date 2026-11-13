"""Build an installable zip of the rule-editor plugin for one test user.

    python plugins/rule-editor/build_plugin.py --user alex

The zip holds the plugin files plus a .mcp.json that points Cowork at the running onboard-mcp
server (HTTP) and says who the user is. Nothing is launched on the user's machine. Standard
library only.
"""

from __future__ import annotations

import argparse
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
INCLUDE = [".claude-plugin", "skills", "commands"]

# Placeholder identities until real authentication exists (same as the rule service accepts).
USERS = {"alex": "author", "blake": "author", "riley": "reviewer"}

# Commands only reviewers get; left out of an author's zip.
REVIEWER_COMMANDS = {"review-queue.md", "approve-change.md", "reject-change.md"}


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--user", required=True, choices=sorted(USERS))
    p.add_argument("--mcp-url", default="http://localhost:8005/mcp",
                   help="where the onboard-mcp server is reachable from Cowork")
    p.add_argument("--out", default=str(HERE / "dist"))
    a = p.parse_args()

    mcp = (HERE / ".mcp.json.template").read_text(encoding="utf-8")
    for key, val in {"__MCP_URL__": a.mcp_url, "__ACTOR__": a.user,
                     "__ROLE__": USERS[a.user]}.items():
        mcp = mcp.replace(key, val)

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"rule-editor-{a.user}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for folder in INCLUDE:
            for f in sorted((HERE / folder).rglob("*")):
                if not f.is_file():
                    continue
                if USERS[a.user] != "reviewer" and f.parent.name == "commands" \
                        and f.name in REVIEWER_COMMANDS:
                    continue
                z.write(f, f.relative_to(HERE).as_posix())
        z.writestr(".mcp.json", mcp)
    print(f"Built {target}")
    print(f"Acting as {a.user} ({USERS[a.user]}); connects to {a.mcp_url}")


if __name__ == "__main__":
    main()
