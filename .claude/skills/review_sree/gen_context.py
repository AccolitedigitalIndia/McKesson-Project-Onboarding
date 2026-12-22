"""Builds the three context documents the review_sree skill reads (all under knowledge/context/):

  api-contract-map.md   routes of every backend with their declared authorization, who calls which service,
                        and which UI files use which API path (from the code: no database needed)
  access-matrix.md      roles, permissions, role-permission mapping, member counts and internal tenants (from the
                        dev database export) plus the routes that require each permission (from the code)
  db-schema-snapshot.md tables, columns, keys, constraints and indexes (from the dev database export)

Usage (repo root):
    python .claude/skills/review_sree/gen_context.py code                       # api-contract-map.md
    python .claude/skills/review_sree/gen_context.py db  <dir with the exports>  # the other two

The database exports are the pipe-separated output of the queries in queries/ (see queries/README.md). They hold schema,
role and permission names, tenant codes of the internal tenants and counts: no user, email or customer data.
Standard library only.
"""

from __future__ import annotations

import ast
import re
import sys
from collections import defaultdict
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "knowledge" / "context"
METHODS = {"get", "post", "put", "patch", "delete"}
SKIP_DIRS = {".venv", "node_modules", "__pycache__", "tests", "itests", "testing", "migrations", "dist"}


def py_files(base: Path):
    for path in sorted(base.rglob("*.py")):
        if not (set(path.relative_to(base).parts) & SKIP_DIRS):
            yield path


def backends() -> list[Path]:
    found: list[Path] = []
    for group in ("apps", "services"):
        for d in sorted((ROOT / group).glob("*")):
            if (d / "src").is_dir() and d.name.startswith("mckesson-onboard"):
                found.append(d)
    return found


def constants() -> dict[str, str]:
    """Module-level NAME = "string" assignments, to turn VIEW_QUEUE into its permission code."""
    out: dict[str, str] = {}
    for d in backends() + [p for p in (ROOT / "packages" / "python").glob("*")]:
        for path in py_files(d):
            try:
                tree = ast.parse(path.read_text(encoding="utf-8"))
            except (SyntaxError, UnicodeDecodeError):
                continue
            for node in tree.body:
                if (
                    isinstance(node, ast.Assign)
                    and len(node.targets) == 1
                    and isinstance(node.targets[0], ast.Name)
                    and isinstance(node.value, ast.Constant)
                    and isinstance(node.value.value, str)
                ):
                    out.setdefault(node.targets[0].id, node.value.value)
    return out


def resolve(text: str, consts: dict[str, str]) -> str:
    return re.sub(r"\b[A-Z][A-Z0-9_]{2,}\b", lambda m: consts.get(m.group(0), m.group(0)), text)


class Route:
    def __init__(self, service: str, method: str, path: str, handler: str, where: str):
        self.service, self.method, self.path, self.handler, self.where = service, method, path, handler, where
        self.authz: list[str] = []
        self.audited = False


def collect_routes(consts: dict[str, str]) -> list[Route]:
    routes: list[Route] = []
    for service_dir in backends():
        for path in py_files(service_dir / "src"):
            try:
                text = path.read_text(encoding="utf-8")
                tree = ast.parse(text)
            except (SyntaxError, UnicodeDecodeError):
                continue
            prefix = ""
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "APIRouter":
                    for kw in node.keywords:
                        if kw.arg == "prefix" and isinstance(kw.value, ast.Constant):
                            prefix = str(kw.value.value)
            for node in ast.walk(tree):
                if not isinstance(node, ast.AsyncFunctionDef | ast.FunctionDef):
                    continue
                route: Route | None = None
                extras: list[str] = []
                for dec in node.decorator_list:
                    call = dec if isinstance(dec, ast.Call) else None
                    func = call.func if call else dec
                    name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
                    if call and name in METHODS and call.args and isinstance(call.args[0], ast.Constant):
                        route = Route(
                            service_dir.name.removeprefix("mckesson-onboard-"),
                            name.upper(),
                            prefix + str(call.args[0].value),
                            node.name,
                            f"{path.relative_to(ROOT).as_posix()}:{node.lineno}",
                        )
                    elif name.startswith(("audited", "requires", "trusted_service")) or name in (
                        "public",
                        "authenticated",
                    ):
                        extras.append(resolve(ast.unparse(dec), consts))
                if route is None:
                    continue
                for e in extras:
                    if e.startswith("audited"):
                        route.audited = True
                    else:
                        route.authz.append(e.lstrip("@"))
                # permission through a dependency (the runner): Depends(needs_any(*ACT))
                for arg in [*node.args.args, *node.args.kwonlyargs]:
                    ann = ast.unparse(arg.annotation) if arg.annotation else ""
                    for dep in re.findall(r"Depends\((needs_any\([^)]*\)|needs\([^)]*\)|required_scope)", ann):
                        route.authz.append("dep:" + resolve(dep, consts))
                routes.append(route)
    return routes


def client_calls() -> dict[str, list[tuple[str, str, str]]]:
    """Outbound service calls: client file -> [(target service, method, path)]."""
    calls: dict[str, list[tuple[str, str, str]]] = defaultdict(list)
    pat = re.compile(r'"(GET|POST|PUT|PATCH|DELETE)"\s*,\s*(f?"[^"]*"|f?\'[^\']*\')')
    for service_dir in backends():
        for path in py_files(service_dir / "src"):
            if "client" not in path.name and "clients" not in path.parts:
                continue
            text = path.read_text(encoding="utf-8")
            target = re.search(r'^\s*service\s*=\s*"([\w-]+)"', text, re.M)
            for m in pat.finditer(text):
                calls[service_dir.name.removeprefix("mckesson-onboard-")].append(
                    (target.group(1) if target else path.stem, m.group(1), m.group(2).strip("f\"'"))
                )
    return calls


def known_callers() -> dict[str, str]:
    out: dict[str, str] = {}
    for service_dir in backends():
        for path in py_files(service_dir / "src"):
            if path.name == "callers.py":
                out[service_dir.name.removeprefix("mckesson-onboard-")] = ", ".join(
                    re.findall(r'"([\w-]+)"', path.read_text(encoding="utf-8").split("KNOWN_CALLERS", 1)[-1][:400])
                ) or "(see file)"
    return out


def ui_usage() -> tuple[dict[str, str], dict[str, list[str]]]:
    api = ROOT / "packages" / "js" / "api-types" / "src" / "api.ts"
    paths = dict(re.findall(r"^\s+(\w+):\s*\"([^\"]+)\"", api.read_text(encoding="utf-8"), re.M)) if api.exists() else {}
    used: dict[str, list[str]] = defaultdict(list)
    for base in sorted((ROOT / "apps").glob("web-*")):
        for path in sorted((base / "src").rglob("*.ts*")):
            text = path.read_text(encoding="utf-8", errors="ignore")
            for key in paths:
                if re.search(rf"API_PATHS\.{key}\b", text):
                    used[key].append(path.relative_to(ROOT).as_posix())
    return paths, used


def write_api_map() -> None:
    consts = constants()
    routes = collect_routes(consts)
    lines = [
        "# API contract and caller map",
        "",
        f"Generated on {date.today()} from the code by `.claude/skills/review_sree/gen_context.py code`. Do not edit by hand:",
        "regenerate. Read by the `review_sree` skill (checks D, E, F). Router prefixes come from `APIRouter(prefix=)` in the",
        "same file; a prefix added by `include_router(..., prefix=)` is not included. `dep:` is a permission or scope taken",
        "through a FastAPI dependency instead of a decorator (the runner). A route with no entry is either declared in the service's `authz_wiring.py`/`main.py` (the two BFFs) or a gap to check.",
        "",
        "## Routes and their declared authorization",
    ]
    by_service: dict[str, list[Route]] = defaultdict(list)
    for r in routes:
        by_service[r.service].append(r)
    wiring_files = {
        d.name.removeprefix("mckesson-onboard-"): p.relative_to(ROOT).as_posix()
        for d in backends()
        for p in (d / "src").rglob("authz_wiring.py")
    }
    for service, items in sorted(by_service.items()):
        lines += ["", f"### {service} ({len(items)} routes)", "", "| Method | Path | Authz | Audited | Handler |", "|---|---|---|---|---|"]
        for r in sorted(items, key=lambda x: (x.path, x.method)):
            wiring = wiring_files.get(service)
            authz = "<br>".join(f"`{a}`" for a in r.authz) or (
                f"no decorator: declared in `{wiring}` / `main.py` (check there)" if wiring else "**none found**"
            )
            lines.append(f"| {r.method} | `{r.path}` | {authz} | {'yes' if r.audited else ''} | `{r.where}` |")
    callers = known_callers()
    lines += ["", "## Who may call which service (`callers.py`, trusted service calls)", ""]
    for service, who in sorted(callers.items()):
        lines.append(f"- **{service}** admits: {who}")
    lines += ["", "## Outbound service calls (client modules)", ""]
    for caller, items in sorted(client_calls().items()):
        lines += [f"### from {caller}", ""]
        seen = set()
        for target, method, path in items:
            if (target, method, path) not in seen:
                seen.add((target, method, path))
                lines.append(f"- {method} `{path}` -> {target}")
        lines.append("")
    paths, used = ui_usage()
    lines += ["## UI to API: `API_PATHS` constants and the files that use them", "", "| Constant | Path | Used by |", "|---|---|---|"]
    for key, path in paths.items():
        files = used.get(key, [])
        shown = "<br>".join(f"`{f}`" for f in files[:4]) + (f"<br>+{len(files) - 4} more" if len(files) > 4 else "")
        lines.append(f"| `{key}` | `{path}` | {shown or 'not used in apps/web-*'} |")
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "api-contract-map.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"api-contract-map.md: {len(routes)} routes in {len(by_service)} services")


def read_export(folder: Path, name: str) -> list[list[str]]:
    path = folder / name
    return [ln.split("|") for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()] if path.exists() else []


def write_db_docs(folder: Path) -> None:
    cols = [r for r in read_export(folder, "schema_cols.txt") if r[0] == "T"]
    cons = read_export(folder, "schema_cons.txt")
    version = next((r[1] for r in cons if r[0] == "V"), "?")
    lines = [
        "# Database schema snapshot (dev)",
        "",
        f"Generated on {date.today()} from the dev database at Alembic revision `{version}` (queries in",
        "`.claude/skills/review_sree/queries/`). Schema only: no row data. A `?` after a type means nullable. The branch under review may be",
        "ahead of this revision: check its migrations. Read by the `review_sree` skill (checks C, E, F).",
        "",
    ]
    by_schema: dict[str, list[list[str]]] = defaultdict(list)
    for r in cols:
        by_schema[r[1].split(".")[0]].append(r)
    cmap: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for r in cons:
        if r[0] == "C" and len(r) >= 4:
            cmap[r[1].replace('"', "")].append((r[2], "|".join(r[3:])))
    imap: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for r in cons:
        if r[0] == "I" and len(r) >= 4:
            imap[r[1]].append((r[2], "|".join(r[3:])))
    kinds = {"p": "PK", "f": "FK", "u": "UNIQUE", "c": "CHECK"}
    for schema, tables in sorted(by_schema.items()):
        lines += [f"## Schema `{schema}` ({len(tables)} tables)", ""]
        for r in tables:
            name = r[1]
            lines += [f"### {name}", "", f"Columns: {r[2]}", ""]
            for kind, text in cmap.get(name, cmap.get(name.split(".", 1)[1], [])):
                lines.append(f"- {kinds.get(kind, kind)}: `{text}`")
            for iname, text in imap.get(name, []):
                if not iname.endswith("_pkey"):
                    lines.append(f"- index `{iname}`: {text}")
            lines.append("")
    (OUT / "db-schema-snapshot.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"db-schema-snapshot.md: {len(cols)} tables")

    data = read_export(folder, "access_data.txt")
    roles = [r for r in data if r[0] == "R"]
    perms = [r for r in data if r[0] == "P"]
    matrix = {r[1]: r[2].split(",") for r in data if r[0] == "M" and len(r) >= 3}
    counts = {r[1]: r[2] for r in data if r[0] == "N"}
    holders: dict[str, list[str]] = defaultdict(list)
    for role, codes in matrix.items():
        for c in codes:
            holders[c].append(role)
    consts = constants()
    needs: dict[str, list[str]] = defaultdict(list)
    for r in collect_routes(consts):
        for a in r.authz:
            for code in re.findall(r"[\w.]+\.[\w.]+", a):
                needs[code].append(f"{r.service} {r.method} {r.path}")
    lines = [
        "# Access matrix (dev)",
        "",
        f"Generated on {date.today()} from the dev database at revision `{version}` and from the code",
        "(`.claude/skills/review_sree/gen_context.py db`). Role and permission names, counts and the internal tenants only: no user data.",
        "The proposed matrix in code is `mckesson_db.permission_matrix`; migrations decide what each environment holds, so",
        "check the branch's migrations against this table. Read by the `review_sree` skill (checks E and F).",
        "",
        "Rules that sit outside this table: a role that holds no permission gets no session; a staff member's roles are the",
        "union over their internal tenants; being in the McKesson tenant is visibility only; who sees which case or task is",
        "decided in `services/mckesson-onboard-workflow-runner/src/app/visibility.py` (see CLAUDE.md, staff tasks).",
        "",
        "## Roles",
        "",
        "| Role | Type | Active | Members | Permissions |",
        "|---|---|---|---|---|",
    ]
    for r in roles:
        name = r[1]
        perms_of = matrix.get(name, [])
        lines.append(
            f"| `{name}` | {r[2]} | {r[3]} | {counts.get(name, '0')} | "
            + (", ".join(f"`{p}`" for p in perms_of) if perms_of else "**none (no session)**")
            + " |"
        )
    lines += ["", "## Permissions", "", "| Code | Active | Held by | Required by routes |", "|---|---|---|---|"]
    for p in perms:
        code = p[1]
        routes_for = needs.get(code, [])
        shown = "<br>".join(f"`{x}`" for x in routes_for[:5]) + (f"<br>+{len(routes_for) - 5} more" if len(routes_for) > 5 else "")
        held = ", ".join(f"`{h}`" for h in holders.get(code, [])) or "**no role**"
        lines.append(f"| `{code}` | {p[2]} | {held} | {shown or 'no route found (may be checked in code or the UI)'} |")
    lines += ["", "## Tenants", "", "| Code | Type | Name | Status | Members |", "|---|---|---|---|---|"]
    for r in data:
        if r[0] == "TI":
            lines.append(f"| `{r[1]}` | {r[2]} | {r[3]} | {r[4]} | {r[5]} |")
    for r in data:
        if r[0] == "TC":
            lines.append(f"| (customer tenants) | {r[1]} | - | {r[2]} | {r[3]} tenants |")
    (OUT / "access-matrix.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"access-matrix.md: {len(roles)} roles, {len(perms)} permissions")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode == "code":
        write_api_map()
    elif mode == "db" and len(sys.argv) > 2:
        write_db_docs(Path(sys.argv[2]))
    else:
        sys.exit(__doc__)
