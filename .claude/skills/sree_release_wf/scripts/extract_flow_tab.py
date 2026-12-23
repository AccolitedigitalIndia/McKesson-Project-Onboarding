"""Read one flow tab of the playback page and write what the release needs to a folder.

Usage: python -I extract_flow_tab.py <playback.html> <flow version> <out_dir>
       <flow version> is written as in the page: v2.3 (tab id v23), v2.2, v2.1, v2 ...

Exit codes: 0 done, 2 the flow version has no tab in the page (the release must stop; the available tabs are listed).

Writes into <out_dir>: <tab>.html (the decoded flow page), <tab>_nodes.js (the flow definition: roles, nodes,
simulator), <tab>_open_items.txt and <tab>_change_log.txt (the open items and the change log of that page).
Read-only on the playback file.
"""

import json
import re
import sys
from pathlib import Path


def main() -> int:
    src, wanted, out = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
    tab = re.sub(r"[^0-9v]", "", wanted.lower())  # "v2.3" -> "v23"
    text = src.read_text(encoding="utf-8")
    available = re.findall(r'<script type="application/json" id="page-(v[0-9]+)">', text)
    m = re.search(r'<script type="application/json" id="page-%s">(.*?)</script>' % re.escape(tab), text, re.S)
    if not m:
        listed = ", ".join(f"v{t[1]}" + ("." + t[2:] if len(t) > 2 else "") for t in available)
        print(f"FAIL: the playback page has no tab for flow version {wanted}. Tabs in the page: {listed}")
        return 2
    page = json.loads(m.group(1).replace("<\\/", "</"))
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{tab}.html").write_text(page, encoding="utf-8")
    scripts = re.findall(r"<script>(.*?)</script>", page, re.S)
    (out / f"{tab}_nodes.js").write_text("\n".join(scripts), encoding="utf-8")
    oq = re.search(r"window\.WF_OQ=\[(.*?)\n\];", page, re.S)
    (out / f"{tab}_open_items.txt").write_text(oq.group(1) if oq else "", encoding="utf-8")
    lg = re.search(r"window\.WF_LOG=(\[.*?\n\]);", page, re.S)
    (out / f"{tab}_change_log.txt").write_text(lg.group(1) if lg else "", encoding="utf-8")
    nodes = len(re.findall(r"^(?:task|sys|dec|ev|ext|wait|fork|auto)\(", page, re.M))
    print(f"{tab}: {len(page)} chars, {nodes} nodes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
