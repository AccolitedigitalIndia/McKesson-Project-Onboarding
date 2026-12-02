"""Build an installable zip of the rule-editor plugin for one user.

    python plugins/rule-editor/build_plugin.py --user alex@mckesson.com
    python plugins/rule-editor/build_plugin.py --user riley@mckesson.com --role reviewer

--user is the email of an active row in onboard."user": the rule service records every change
against that user. --role is author (the default) or reviewer.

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
ROLES = ("author", "reviewer")


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--user", required=True, help="email of the onboard user, e.g. alex@mckesson.com")
    p.add_argument("--role", default="author", choices=ROLES)
    p.add_argument(
        "--mcp-url",
        default="http://localhost:8005/mcp",
        help="where the onboard-mcp server is reachable from Cowork",
    )
    p.add_argument("--out", default=str(HERE / "dist"))
    a = p.parse_args()

    email = a.user.strip()
    if "@" not in email:
        p.error("--user must be the user's email address")

    mcp = (HERE / ".mcp.json.template").read_text(encoding="utf-8")
    for key, val in {"__MCP_URL__": a.mcp_url, "__ACTOR__": email, "__ROLE__": a.role}.items():
        mcp = mcp.replace(key, val)

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    safe_name = email.replace("@", "_at_")
    target = out / f"rule-editor-{safe_name}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for folder in INCLUDE:
            for f in sorted((HERE / folder).rglob("*")):
                if f.is_file():
                    z.write(f, f.relative_to(HERE).as_posix())
        z.writestr(".mcp.json", mcp)
    print(f"Built {target}")
    print(f"Acting as {email} ({a.role}); connects to {a.mcp_url}")


if __name__ == "__main__":
    main()


if __name__ == "__main__":
    main()
