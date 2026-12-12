"""Build an installable zip of the rule-editor plugin for one test user.

    ONBOARD_MCP_CLIENT_TOKEN=<secret> python plugins/rule-editor/build_plugin.py \
        --user-uid <onboard.user uid> --label alex

The zip holds the plugin files plus a .mcp.json that points Cowork at the running onboard-mcp
server (HTTP), carries the client token (ONBOARD_MCP_CLIENT_TOKEN, the interim shared secret) and
says who the user is by their onboard.user uid. The zip therefore holds a secret: do not share or
commit it. What the user may do (author or reviewer) is decided by their permissions in the
database, not by anything in this file. Nothing is launched on the user's machine. Standard
library only.
"""

from __future__ import annotations

import argparse
import os
import uuid
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
INCLUDE = [".claude-plugin", "skills", "commands"]

def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--user-uid", required=True, type=uuid.UUID, help="the user's onboard.user uid")
    p.add_argument("--label", default="user", help="only names the zip file (letters and digits)")
    p.add_argument("--mcp-url", default="http://localhost:8005/mcp",
                   help="where the onboard-mcp server is reachable from Cowork")
    p.add_argument("--out", default=str(HERE / "dist"))
    a = p.parse_args()

    token = os.environ.get("ONBOARD_MCP_CLIENT_TOKEN", "").strip()
    if not token:
        p.error("set ONBOARD_MCP_CLIENT_TOKEN (the secret onboard-mcp expects) in the environment")
    label = "".join(c for c in a.label if c.isalnum()) or "user"

    mcp = (HERE / ".mcp.json.template").read_text(encoding="utf-8")
    for key, val in {"__MCP_URL__": a.mcp_url, "__ACTOR_UID__": str(a.user_uid),
                     "__CLIENT_TOKEN__": token}.items():
        mcp = mcp.replace(key, val)

    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    target = out / f"rule-editor-{label}.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for folder in INCLUDE:
            for f in sorted((HERE / folder).rglob("*")):
                if f.is_file():
                    z.write(f, f.relative_to(HERE).as_posix())
        z.writestr(".mcp.json", mcp)
    print(f"Built {target}")
    print(f"Acting as user {a.user_uid}; connects to {a.mcp_url}")


if __name__ == "__main__":
    main()
