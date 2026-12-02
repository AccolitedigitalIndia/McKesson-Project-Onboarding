// Builds the Python side of the project, the way `turbo run build` builds the JavaScript side.
//
//   1. Every Python project: `poetry check --lock`. The pyproject.toml and poetry.lock must agree,
//      otherwise the same commit installs different dependencies on different days.
//   2. Every installable package (one that does not set `package-mode = false`): `poetry build`,
//      which writes a wheel and a source archive to its dist/ folder.
//
// Applications and services are not packaged here: they ship as container images.
import { execSync } from "node:child_process";
import { readdirSync, readFileSync, rmSync, statSync } from "node:fs";
import { join, relative, resolve } from "node:path";

const ROOT = resolve(import.meta.dirname ?? ".", "..");
const SKIP = new Set([
  "node_modules",
  ".venv",
  "__pycache__",
  "dist",
  ".git",
  ".turbo",
  ".mypy_cache",
  ".ruff_cache",
  ".pytest_cache",
]);

function findPyprojects(dir) {
  const found = [];
  for (const entry of readdirSync(dir)) {
    if (SKIP.has(entry)) continue;
    const full = join(dir, entry);
    if (statSync(full).isDirectory()) found.push(...findPyprojects(full));
    else if (entry === "pyproject.toml" && full !== join(ROOT, "pyproject.toml")) found.push(full);
  }
  return found;
}

const isInstallablePackage = (pyproject) =>
  !/^\s*package-mode\s*=\s*false\s*$/m.test(readFileSync(pyproject, "utf8"));

function run(command, cwd) {
  execSync(command, { cwd, stdio: "inherit" });
}

let failed = false;
const built = [];

for (const pyproject of findPyprojects(ROOT).sort()) {
  const dir = resolve(pyproject, "..");
  const name = relative(ROOT, dir).replaceAll("\\", "/");
  try {
    console.log(`\n== ${name}: poetry check --lock`);
    run("poetry check --lock", dir);
    if (isInstallablePackage(pyproject)) {
      console.log(`== ${name}: poetry build`);
      rmSync(join(dir, "dist"), { recursive: true, force: true }); // never ship a stale artifact
      run("poetry build", dir);
      built.push(name);
    }
  } catch {
    console.error(`build-python: failed in ${name}`);
    failed = true;
  }
}

if (failed) process.exit(1);
console.log(
  `\nbuild-python: all Python projects are consistent; built ${built.length} package(s)` +
    (built.length ? `: ${built.join(", ")}.` : "."),
);
