"""Builds the three context documents the sree_reviews skill reads (all under knowledge/context/):

  api-contract-map.md   routes of every backend with their declared authorization, who calls which service,
                        and which UI files use which API path (from the code: no database needed)
  access-matrix.md      roles, permissions, role-permission mapping, member counts and internal tenants (from the
                        dev database export) plus the routes that require each permission (from the code)
  db-schema-snapshot.md tables, columns, keys, constraints and indexes (from the dev database export)
  ui-access-map.md      every UI route of both apps with its guard and the API paths its code reaches, matched to the
                        backend route's declared authorization (from the code)
  env-parity.md         Helm config keys and secrets per service, dev against QA (from the values files)
  known-gaps.md         TODO / FIXME / "pending" / "not yet built" markers in the code (from the code)

Usage (repo root):
    python .claude/skills/sree_reviews/scripts/gen_context.py code                       # api-contract-map, ui-access-map, env-parity, known-gaps
    python .claude/skills/sree_reviews/scripts/gen_context.py check                      # same, fails if a committed file is stale (CI)
    python .claude/skills/sree_reviews/scripts/gen_context.py db  <dir with the exports>  # the other two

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

ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / "knowledge" / "context"
METHODS = {"get", "post", "put", "patch", "delete"}
SKIP_DIRS = {".venv", "node_modules", "__pycache__", "tests", "itests", "testing", "migrations", "dist"}


def skipped(parts: tuple[str, ...], names: set[str]) -> bool:
    """A folder to leave out; a virtualenv may be called `.venv`, `.venv-311`, `venv`, ..."""
    return any(part in names or part.startswith((".venv", "venv")) for part in parts[:-1])


def write_file(path: Path, text: str) -> None:
    """Always LF, so the output is the same on Windows and Linux (the CI drift check compares it)."""
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def py_files(base: Path):
    for path in sorted(base.rglob("*.py")):
        if not skipped(path.relative_to(base).parts, SKIP_DIRS):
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
    for d in backends() + [p for p in sorted((ROOT / "packages" / "python").glob("*"))]:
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
        "Generated from the code by `.claude/skills/sree_reviews/scripts/gen_context.py code`, and checked for drift in CI. Do not edit by hand:",
        "regenerate. Read by the `sree_reviews` skill (checks D, E, F). Router prefixes come from `APIRouter(prefix=)` in the",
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
    write_file(OUT / "api-contract-map.md", "\n".join(lines) + "\n")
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
        "`.claude/skills/sree_reviews/queries/`). Schema only: no row data. A `?` after a type means nullable. The branch under review may be",
        "ahead of this revision: check its migrations. Read by the `sree_reviews` skill (checks C, E, F).",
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
    write_file(OUT / "db-schema-snapshot.md", "\n".join(lines) + "\n")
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
        "(`.claude/skills/sree_reviews/scripts/gen_context.py db`). Role and permission names, counts and the internal tenants only: no user data.",
        "The proposed matrix in code is `mckesson_db.permission_matrix`; migrations decide what each environment holds, so",
        "check the branch's migrations against this table. Read by the `sree_reviews` skill (checks E and F).",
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
    write_file(OUT / "access-matrix.md", "\n".join(lines) + "\n")
    print(f"access-matrix.md: {len(roles)} roles, {len(perms)} permissions")


# ---------------------------------------------------------------- UI access map

IMPORT_RE = re.compile(r"""(?:from|import)\s+["']([^"']+)["']""")


def resolve_import(base: Path, spec: str) -> Path | None:
    if not spec.startswith("."):
        return None
    target = (base.parent / spec).resolve()
    candidates = [target]
    candidates += [Path(str(target) + ext) for ext in (".ts", ".tsx")]
    candidates += [target / f"index{ext}" for ext in (".ts", ".tsx")]
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def api_reach(start: Path, paths: dict[str, str], depth: int = 3) -> list[str]:
    """API paths reachable from a UI file through relative imports (depth 3: page -> hook -> api module)."""
    seen: set[Path] = set()
    found: list[str] = []
    frontier = [start]
    for _ in range(depth + 1):
        nxt: list[Path] = []
        for path in frontier:
            if path in seen:
                continue
            seen.add(path)
            text = path.read_text(encoding="utf-8", errors="ignore")
            for key in re.findall(r"API_PATHS\.(\w+)", text):
                if key in paths and paths[key] not in found:
                    found.append(paths[key])
            for lit in re.findall(r"[\"'`](/(?:api|wfr)/[\w/\-:${}.]*)", text):
                lit = re.sub(r"\$\{[^}]*\}", ":x", lit)
                if lit not in found:
                    found.append(lit)
            for spec in IMPORT_RE.findall(text):
                target = resolve_import(path, spec)
                if target:
                    nxt.append(target)
        frontier = nxt
    return found


def norm(path: str) -> str:
    path = re.sub(r"^/api(?=/)", "", path)
    return re.sub(r"(\{[^}]*\}|:\w+|\$\w+)", "{}", path.split("?")[0]).rstrip("/") or "/"


def guard_tokens(text: str) -> list[str]:
    out: list[str] = []
    checks = [
        (r"hasRole\(\s*access\s*,\s*STAFF_ROLES\.(\w+)", "role `{}` only"),
        (r"canUseWfConsole", "console permission (`canUseWfConsole`)"),
        (r"queueRolesOf", "must hold the queue role named in the URL"),
        (r"access-denied", "redirects to /access-denied when refused"),
        (r"accessOrSignIn|loadAccess", "signed-in staff with granted access"),
        (r"redirect\(\{\s*to:\s*\"/login\"", "redirects to /login without a session"),
        (r"isConsoleEnabled|consoleFlag", "console feature flag"),
    ]
    for pat, label in checks:
        for m in re.finditer(pat, text):
            lab = label.format(m.group(1)) if m.groups() else label
            if lab not in out:
                out.append(lab)
    return out


def ui_routes() -> list[tuple[str, str, str, list[str], str]]:
    """(app, path, guard, api paths, file:line)."""
    paths = ui_usage()[0]
    rows: list[tuple[str, str, str, list[str], str]] = []
    router = ROOT / "apps" / "web-internal" / "src" / "router.tsx"
    if router.exists():
        text = router.read_text(encoding="utf-8")
        starts = [m.start() for m in re.finditer(r"createRoute\(\{", text)] + [len(text)]
        name_to_spec: dict[str, str] = {}
        for m in re.finditer(r"import\s*\{([^}]*)\}\s*from\s*\"(\.[^\"]+)\"", text):
            for name in m.group(1).split(","):
                name_to_spec[name.strip().split(" as ")[-1]] = m.group(2)
        for a, b in zip(starts, starts[1:]):
            block = text[a:b]
            pm = re.search(r"path:\s*\"([^\"]+)\"", block)
            if not pm:
                continue
            guard = "; ".join(guard_tokens(block)) or "none (reachable without a session)"
            comp = re.search(r"component:\s*(\w+)", block)
            reach: list[str] = []
            if comp and comp.group(1) in name_to_spec:
                target = resolve_import(router, name_to_spec[comp.group(1)])
                if target:
                    reach = api_reach(target, paths)
            line = text[:a].count("\n") + 1
            rows.append(("web-internal", pm.group(1), guard, reach, f"apps/web-internal/src/router.tsx:{line}"))
    base = ROOT / "apps" / "web-customer" / "src" / "routes"
    for path in sorted(base.rglob("*.tsx")):
        if "__tests__" in path.parts:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        starts = [m.start() for m in re.finditer(r"createRoute\(\{", text)] + [len(text)]
        reach = api_reach(path, paths)
        for a, b in zip(starts, starts[1:]):
            block = text[a:b]
            pm = re.search(r"path:\s*[\"']([^\"']+)[\"']", block)
            if not pm:
                continue
            parent = re.search(r"getParentRoute:\s*\(\)\s*=>\s*(\w+)", block)
            shown = pm.group(1) + (f" (under {parent.group(1)})" if parent and parent.group(1) != "rootRoute" else "")
            guard = "; ".join(guard_tokens(block)) or ("beforeLoad (custom)" if "beforeLoad" in block else "none")
            line = text[:a].count("\n") + 1
            rows.append(("web-customer", shown, guard, reach, f"{path.relative_to(ROOT).as_posix()}:{line}"))
    return rows


def write_ui_map() -> None:
    consts = constants()
    by_path: dict[str, set[str]] = defaultdict(set)
    for r in collect_routes(consts):
        if r.service in ("bff-internal", "bff-customer"):
            by_path[norm(r.path)].add(r.authz[0] if r.authz else "declared in authz_wiring")
    lines = [
        "# UI access map",
        "",
        "Generated from the code by `.claude/skills/sree_reviews/scripts/gen_context.py code`, and checked for drift in CI. Do not edit by hand.",
        "Read by the `sree_reviews` skill (checks D, E, F, L).",
        "",
        "What the browser guards (a route guard decides only what to show: the backend enforces every call) next to the API paths",
        "the page's code reaches (relative imports, three levels deep, `API_PATHS.*` and literal `/api/` or `/wfr/` paths) and the",
        "authorization the matching BFF route declares (matched by normalised path; `declared in authz_wiring` means the route",
        "is declared in the BFF's `authz_wiring.py`). The staff app gates by ROLE name; the backend by PERMISSION: a role",
        "gate in the UI with no matching permission on the route, or a route a role may call but the page hides, is a finding.",
        "",
    ]
    routes = sorted(ui_routes())
    for app in ("web-internal", "web-customer"):
        lines += [
            f"## {app}",
            "",
            "| Route | UI guard | API paths reached | Backend authorization of those paths | Source |",
            "|---|---|---|---|---|",
        ]
        for a, path, guard, reach, where in routes:
            if a != app:
                continue
            auth: list[str] = []
            for p in reach:
                for x in sorted(by_path.get(norm(p), [])):
                    auth.append(f"`{p}`: `{x}`")
            reached = "<br>".join(f"`{p}`" for p in reach[:6]) or "-"
            lines.append(f"| `{path}` | {guard} | {reached} | {'<br>'.join(auth[:6]) or '-'} | `{where}` |")
        lines.append("")
    write_file(OUT / "ui-access-map.md", "\n".join(lines))
    print(f"ui-access-map.md: {len(routes)} UI routes")


# ---------------------------------------------------------------- env parity


def values_for(env: str) -> dict[str, dict[str, set[str]]]:
    """service -> {'config': {KEY,...}, 'secrets': {ENVNAME,...}} from the env's values files."""
    out: dict[str, dict[str, set[str]]] = defaultdict(lambda: {"config": set(), "secrets": set()})
    for path in sorted((ROOT / "infra" / "devops" / "values").glob(f"values*-{env}.yaml")):
        service = ""
        top = ""
        mode = ""
        for raw in path.read_text(encoding="utf-8").splitlines():
            if not raw.strip() or raw.lstrip().startswith("#"):
                continue
            indent = len(raw) - len(raw.lstrip())
            line = raw.strip()
            if indent == 0:
                top = line.split(":")[0]
                service, mode = ("bff-customer" if top == "bffCustomer" else ""), ""
                continue
            if top == "services" and indent == 2 and line.endswith(":"):
                service, mode = line[:-1], ""
                continue
            if top == "bffCustomer" and indent == 2 and line.startswith("config:"):
                mode = "config"
                continue
            if top == "services" and indent == 4 and line in ("config:", "secrets:"):
                mode = line[:-1]
                continue
            if not service:
                continue
            if mode == "config" and re.match(r"[A-Z][A-Z0-9_]+:", line):
                out[service]["config"].add(line.split(":")[0])
            elif mode == "secrets":
                m = re.search(r"envName:\s*([A-Z0-9_]+)", line)
                if m:
                    out[service]["secrets"].add(m.group(1))
            elif top == "services" and indent == 4:
                mode = ""
    return out


def write_env_parity() -> None:
    dev, qa = values_for("dev"), values_for("qa")
    lines = [
        "# Environment parity: dev against QA (Helm values)",
        "",
        "Generated from `infra/devops/values/values*-dev.yaml` and `values*-qa.yaml` by `.claude/skills/sree_reviews/scripts/gen_context.py code`,",
        "checked for drift in CI. Do not edit by hand. Read by the `sree_reviews` skill (check J). Names only, never values.",
        "A key set in one environment and not the other is listed: it may be intended (a dev-only switch) or a forgotten value.",
        "Keys that a service's chart default supplies are not in the values files and so not listed here.",
        "",
        "| Service | Kind | Only in dev | Only in QA |",
        "|---|---|---|---|",
    ]
    for service in sorted(set(dev) | set(qa)):
        for kind in ("config", "secrets"):
            d = dev.get(service, {}).get(kind, set())
            q = qa.get(service, {}).get(kind, set())
            if d - q or q - d:
                only_d = ", ".join(f"`{k}`" for k in sorted(d - q)) or "-"
                only_q = ", ".join(f"`{k}`" for k in sorted(q - d)) or "-"
                lines.append(f"| {service} | {kind} | {only_d} | {only_q} |")
    only_dev = sorted(set(dev) - set(qa))
    only_qa = sorted(set(qa) - set(dev))
    lines += [
        "",
        f"Services with values in dev only: {', '.join(only_dev) or 'none'}. In QA only: {', '.join(only_qa) or 'none'}.",
        "",
    ]
    write_file(OUT / "env-parity.md", "\n".join(lines))
    print("env-parity.md written")


# ---------------------------------------------------------------- known gaps


def write_known_gaps() -> None:
    pat = re.compile(
        r"\b(TODO|FIXME|XXX|HACK)\b|pending (?:product|sign-?off|confirmation)|not yet (?:built|implemented)|placeholder",
        re.I,
    )
    rows: list[tuple[str, int, str]] = []
    skip = SKIP_DIRS | {"build", ".turbo"}
    for base in [ROOT / "apps", ROOT / "services", ROOT / "packages"]:
        for path in sorted(base.rglob("*")):
            if path.suffix not in (".py", ".ts", ".tsx") or skipped(path.relative_to(base).parts, skip):
                continue
            for i, line in enumerate(path.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                if pat.search(line) and not re.search(r"placeholder\s*[=:]|placeholder-", line, re.I):
                    rows.append((path.relative_to(ROOT).as_posix(), i, line.strip()[:140].replace("|", "\\|")))
    lines = [
        "# Known gaps (markers in the code)",
        "",
        "Generated by `.claude/skills/sree_reviews/scripts/gen_context.py code`; not checked in CI (it changes with every comment). Lines with",
        'TODO / FIXME / XXX / HACK, "pending product / sign-off / confirmation", "not yet built / implemented" or "placeholder"',
        "(HTML `placeholder=` attributes left out). A reviewer should not flag these as new problems unless the change relies on them.",
        "",
        f"{len(rows)} markers.",
        "",
        "| File | Line | Text |",
        "|---|---|---|",
    ]
    lines += [f"| `{p}` | {n} | {t} |" for p, n, t in rows]
    write_file(OUT / "known-gaps.md", "\n".join(lines) + "\n")
    print(f"known-gaps.md: {len(rows)} markers")


def write_all_code() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    write_api_map()
    write_ui_map()
    write_env_parity()
    write_known_gaps()


def check() -> None:
    """Regenerate the code-derived documents (all but known-gaps) and fail if a committed file changed."""
    import subprocess

    write_all_code()
    names = ["api-contract-map.md", "ui-access-map.md", "env-parity.md"]
    files = [f"knowledge/context/{n}" for n in names]
    result = subprocess.run(
        ["git", "status", "--porcelain", "--", *files], cwd=ROOT, capture_output=True, text=True
    )
    if result.stdout.strip():
        print(result.stdout)
        sys.exit(
            "These context documents are stale. Run `python .claude/skills/sree_reviews/scripts/gen_context.py code` and commit them."
        )
    print("context documents are up to date")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else ""
    if mode == "code":
        write_all_code()
    elif mode == "check":
        check()
    elif mode == "db" and len(sys.argv) > 2:
        write_db_docs(Path(sys.argv[2]))
    else:
        sys.exit(__doc__)
