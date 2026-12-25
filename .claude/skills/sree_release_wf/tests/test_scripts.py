"""Unit tests of the check scripts of sree_release_wf: fixture tab files and SQL snippets, no database, no network.

Run: python -m pytest .claude/skills/sree_release_wf/tests
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"

NODES = """\
const ROLES = {
 sales:{n:'Sales AE',code:'sales.account_manager'},
 gpo:{n:'GPO specialist',code:'gpo.specialist'},
};
task('s1',1,'sales','Sales review of what was found','x',[O('Release to the customer'),O('Cancel the case (a reason is required)')]);
task('s2',6,'gpo','Close the case','x',[]);
dec('d1',3,'Documents validated',[O('All validations pass'),O('A validation fails')]);
ext('e1',2,'Okta event: the invitation email bounced');
status='Validation in progress';
"""


def run(script: str, *args: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", str(SCRIPTS / script), *map(str, args)],
        capture_output=True,
        text=True,
        check=False,
    )


def write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


# --- check_labels -------------------------------------------------------------------------------


def test_check_labels_reports_a_title_the_sql_lacks(tmp_path: Path) -> None:
    nodes = write(tmp_path / "n.js", NODES)
    sql = write(tmp_path / "w.sql", '"title": "Sales review of what was found", "Release to the customer"')
    out = run("check_labels.py", nodes, sql).stdout
    assert "[task title] Close the case" in out
    assert "[answer] Cancel the case" in out
    assert "Sales review of what was found" not in out.split("not in the SQL:")[1]


def test_check_labels_ignores_a_trailing_note(tmp_path: Path) -> None:
    nodes = write(tmp_path / "n.js", NODES)
    sql = write(
        tmp_path / "w.sql",
        "Sales review of what was found Release to the customer Cancel the case Close the case "
        "All validations pass A validation fails",
    )
    assert "0 not in the SQL" in run("check_labels.py", nodes, sql).stdout


def test_check_labels_needs_two_arguments() -> None:
    assert run("check_labels.py").returncode == 2


# --- check_roles --------------------------------------------------------------------------------


def _sql_task(title: str, role: str) -> str:
    return f""""title": "{title}", "when": {{}}, "role": "{role}", "user_type": "internal"}}')"""


def test_check_roles_accepts_the_same_role_and_an_alias(tmp_path: Path) -> None:
    nodes = write(tmp_path / "n.js", NODES)
    sql = write(
        tmp_path / "w.sql",
        _sql_task("Sales review of what was found", "bd.sales_ae") + "\n" + _sql_task("Close the case", "gpo.specialist"),
    )
    res = run("check_roles.py", nodes, sql)
    assert res.returncode == 0, res.stdout


def test_check_roles_reports_a_different_role(tmp_path: Path) -> None:
    nodes = write(tmp_path / "n.js", NODES)
    sql = write(
        tmp_path / "w.sql",
        _sql_task("Sales review of what was found", "bd.sales_ae") + "\n" + _sql_task("Close the case", "credit.specialist"),
    )
    res = run("check_roles.py", nodes, sql)
    assert res.returncode == 1
    assert "'gpo.specialist' / SQL 'credit.specialist'" in res.stdout


# --- check_open_items ---------------------------------------------------------------------------

ITEMS = "{id:'Q1',owner:'Carlos',badge:'TBD-UI',nodes:['s1']},\n{id:'Q2',owner:'Ana',nodes:['s2']},"


def _oq(text: str) -> str:
    return f'"open_question": "{text}"'


def test_check_open_items_passes_when_every_open_item_is_shown(tmp_path: Path) -> None:
    nodes = write(tmp_path / "n.js", NODES)
    items = write(tmp_path / "i.txt", ITEMS)
    sql = write(tmp_path / "w.sql", _oq("TBD-UI\\nOpen item Q1 (owner: Carlos)") + _oq("TBD\\nOpen item Q2 (owner: Ana)"))
    res = run("check_open_items.py", nodes, items, sql)
    assert res.returncode == 0, res.stdout


def test_check_open_items_flags_missing_stale_and_badge(tmp_path: Path) -> None:
    nodes = write(tmp_path / "n.js", NODES)
    items = write(tmp_path / "i.txt", ITEMS)
    # Q1 shown without its badge line, Q2 not shown at all, Q10 is not open on the tab
    sql = write(tmp_path / "w.sql", _oq("Open item Q1") + _oq("Open item Q10") + _oq("a plain note"))
    res = run("check_open_items.py", nodes, items, sql)
    assert res.returncode == 1
    assert "must start with the tab's badge TBD-UI" in res.stdout
    assert "no open_question names it" in res.stdout
    assert "Q10 is named in the SQL but is not open on the tab" in res.stdout
    assert "open_question without an open item" in res.stdout


# --- check_playable -----------------------------------------------------------------------------


def test_check_playable_lists_what_neither_sql_nor_console_has(tmp_path: Path) -> None:
    nodes = write(tmp_path / "n.js", NODES)
    sql = write(tmp_path / "w.sql", "All validations pass")
    src = tmp_path / "src"
    src.mkdir()
    write(src / "Card.tsx", "A validation fails")
    res = run("check_playable.py", nodes, sql, src)
    assert res.returncode == 1
    assert "invitation email bounced" in res.stdout
    assert "Validation in progress" in res.stdout
    assert "All validations pass" not in res.stdout.split("\n\n")[0]


def test_check_playable_is_quiet_when_everything_exists(tmp_path: Path) -> None:
    nodes = write(tmp_path / "n.js", NODES)
    sql = write(tmp_path / "w.sql", "All validations pass A validation fails Okta event the invitation Validation in progress")
    src = tmp_path / "src"
    src.mkdir()
    write(src / "a.ts", "")
    assert run("check_playable.py", nodes, sql, src).returncode == 0


def test_check_playable_flags_a_batch_title_and_a_bound_document_list(tmp_path: Path) -> None:
    nodes = write(tmp_path / "n.js", "")
    sql = write(
        tmp_path / "w.sql",
        "UPDATE x SET documents = '[1]' WHERE s.code = 'S03'\n"
        '"title": "Sign the GPO documents (3 in one signing request)"',
    )
    src = tmp_path / "src"
    src.mkdir()
    res = run("check_playable.py", nodes, sql, src)
    assert res.returncode == 1
    assert "step S03 binds documents" in res.stdout
    assert "task title with a batch count" in res.stdout


# --- extract_flow_tab ---------------------------------------------------------------------------


def _page(tab_html: str, tab: str = "v24") -> str:
    return f'<script type="application/json" id="page-{tab}">{json.dumps(tab_html).replace("</", "<\\/")}</script>'


def test_extract_flow_tab_writes_the_files(tmp_path: Path) -> None:
    flow = "<script>window.WF_OQ=[\n{id:'Q1'}\n];\nwindow.WF_LOG=[\n{r:1}\n];\ntask('a',1,'x','t','d',[]);</script>"
    page = write(tmp_path / "p.html", _page(flow))
    out = tmp_path / "out"
    res = run("extract_flow_tab.py", page, "v2.4", out)
    assert res.returncode == 0, res.stdout
    assert "task('a'" in (out / "v24_nodes.js").read_text(encoding="utf-8")
    assert "{id:'Q1'}" in (out / "v24_open_items.txt").read_text(encoding="utf-8")
    assert "{r:1}" in (out / "v24_change_log.txt").read_text(encoding="utf-8")


def test_extract_flow_tab_fails_and_lists_tabs_when_the_version_is_missing(tmp_path: Path) -> None:
    page = write(tmp_path / "p.html", _page("<p>x</p>", "v23"))
    res = run("extract_flow_tab.py", page, "v2.9", tmp_path / "out")
    assert res.returncode == 2
    assert "no tab for flow version v2.9" in res.stdout
    assert "v2.3" in res.stdout
