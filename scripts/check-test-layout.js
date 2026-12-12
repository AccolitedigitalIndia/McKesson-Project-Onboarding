#!/usr/bin/env node
/**
 * Test layout check: every test lives where docs/testing-standard.md says.
 *
 *   unit tests         <project>/tests/       no database, no network, no running service
 *   integration tests  <project>/int-tests/   needs a database, another service or the full app
 *
 * A project is the nearest folder above the file that holds a pyproject.toml or a package.json.
 * Tracked files only (git ls-files), so a local virtualenv or node_modules never counts.
 *
 * Rules (rule id: what it catches)
 *   misplaced:   a test file whose first folder under its project is not tests/ or int-tests/
 *   banned-dir:  a folder named integration/, int-test/ or __tests__/ on the way to a test file
 *   db-in-unit:  a Python file under tests/ that opens a database (a unit test must not; move it to
 *                int-tests/). A text heuristic, so a false hit goes in the exceptions file.
 *
 * Usage
 *   node scripts/check-test-layout.js            report only, exit 0 (the baseline while the repo moves)
 *   node scripts/check-test-layout.js --strict   exit 1 when any violation is left (CI, once clean)
 *   node scripts/check-test-layout.js --verbose  list every file, not the first few of each group
 *
 * Known exceptions are in scripts/test-layout-exceptions.json (a path prefix and the reason).
 */
import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";

const ROOT = resolve(import.meta.dirname ?? ".", "..");
const args = new Set(process.argv.slice(2));
const STRICT = args.has("--strict");
const VERBOSE = args.has("--verbose");

const UNIT_DIR = "tests";
const INT_DIR = "int-tests";
const BANNED_DIRS = new Set(["integration", "int-test", "__tests__"]);

const PY_TEST = /(^|\/)(test_[^/]+|[^/]+_test)\.py$/;
const JS_TEST = /(^|\/)[^/]+\.(test|spec)\.(ts|tsx|js|jsx|mjs|cjs)$/;
const DB_MARKERS = [
  /TEST_DATABASE_URL/,
  /create_async_engine\s*\(/,
  /\bcreate_engine\s*\(/,
  /asyncpg\.(connect|create_pool)/,
  /psycopg2?\.connect/,
  /testcontainers/,
];

const git = (...a) =>
  execFileSync("git", a, { cwd: ROOT, encoding: "utf8", maxBuffer: 64 * 1024 * 1024 });
const tracked = git("ls-files").split("\n").filter(Boolean);

const exceptions = existsSync(join(ROOT, "scripts/test-layout-exceptions.json"))
  ? JSON.parse(readFileSync(join(ROOT, "scripts/test-layout-exceptions.json"), "utf8"))
  : [];
const excepted = (file) => exceptions.find((e) => file.startsWith(e.path));

// the folders that make a project
const projectDirs = new Set(
  tracked
    .filter((f) => /(^|\/)(pyproject\.toml|package\.json)$/.test(f))
    .map((f) => (f.includes("/") ? dirname(f) : "."))
);
function projectOf(file) {
  let dir = dirname(file);
  while (dir !== ".") {
    if (projectDirs.has(dir)) return dir;
    dir = dirname(dir);
  }
  return ".";
}

const violations = []; // { rule, project, file, why }
let checked = 0;
let skipped = 0;
for (const file of tracked) {
  const isPy = PY_TEST.test(file);
  if (!isPy && !JS_TEST.test(file)) continue;
  if (excepted(file)) {
    skipped++;
    continue;
  }
  checked++;
  const project = projectOf(file);
  const rel = project === "." ? file : file.slice(project.length + 1);
  const parts = rel.split("/");
  const top = parts[0];
  const add = (rule, why) => violations.push({ rule, project, file, why });

  const banned = parts.slice(0, -1).find((p) => BANNED_DIRS.has(p));
  if (banned) add("banned-dir", `folder "${banned}/" is not part of the standard`);
  if (top !== UNIT_DIR && top !== INT_DIR && !banned) {
    add("misplaced", `first folder is "${top}", expected ${UNIT_DIR}/ or ${INT_DIR}/`);
  }
  if (isPy && top === UNIT_DIR && !banned) {
    const text = readFileSync(join(ROOT, file), "utf8");
    const hit = DB_MARKERS.find((re) => re.test(text));
    if (hit) add("db-in-unit", `opens a database (${hit.source}); belongs in ${INT_DIR}/`);
  }
}

const byProject = new Map();
for (const v of violations) {
  if (!byProject.has(v.project)) byProject.set(v.project, []);
  byProject.get(v.project).push(v);
}

console.log(`Test layout: ${checked} test files checked, ${skipped} excepted, ${violations.length} violations\n`);
for (const [project, list] of [...byProject].sort()) {
  const rules = {};
  for (const v of list) rules[v.rule] = (rules[v.rule] ?? 0) + 1;
  console.log(
    `${project}  ${list.length}  (${Object.entries(rules)
      .map(([r, n]) => `${r}=${n}`)
      .join(", ")})`
  );
  const shown = VERBOSE ? list : list.slice(0, 3);
  for (const v of shown) console.log(`    ${v.file}\n        ${v.rule}: ${v.why}`);
  if (shown.length < list.length) console.log(`    ... ${list.length - shown.length} more (--verbose)`);
}
if (violations.length === 0) console.log("Every test is where the standard puts it.");
else console.log(`\nStandard: docs/testing-standard.md. ${STRICT ? "Failing (--strict)." : "Report only (add --strict to fail)."}`);

process.exit(STRICT && violations.length > 0 ? 1 : 0);
