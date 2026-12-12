#!/usr/bin/env node
/**
 * Test layout check: every test lives where docs/testing-standard.md says.
 *
 *   unit tests         <project>/tests/       no database, no network, no running service
 *   integration tests  <project>/itests/   needs a database, another service or the full app
 *
 * A project is the nearest folder above the file that holds a pyproject.toml or a package.json.
 * Tracked files only (git ls-files), so a local virtualenv or node_modules never counts.
 *
 * Rules (rule id: what it catches)
 *   misplaced:   a test file whose first folder under its project is not tests/ or itests/
 *   banned-dir:  a folder named integration/, int-test/, int-tests/, unit/ or __tests__/ on the way to a test file
 *   stale-doc:   a tracked .md file that points at an old test path (tests/unit/, tests/integration/,
 *                int-test/, int-tests/); docs/superpowers (dated plans) and the standard itself are skipped
 *   db-in-unit:  a Python file under tests/ that opens a database (a unit test must not; move it to
 *                itests/). A text heuristic, so a false hit goes in the exceptions file.
 *
 * Usage
 *   node scripts/check-test-layout.js            report only, exit 0 (the baseline while the repo moves)
 *   node scripts/check-test-layout.js --strict-py exit 1 when a Python test or a doc breaks the standard (CI today)
 *   node scripts/check-test-layout.js --strict   exit 1 when any violation is left (CI, once the JS tests move too)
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
const STRICT_PY = args.has("--strict-py");
const VERBOSE = args.has("--verbose");

const UNIT_DIR = "tests";
const INT_DIR = "itests";
const BANNED_DIRS = new Set(["integration", "int-test", "int-tests", "unit", "__tests__"]);

const PY_TEST = /(^|\/)(test_[^/]+|[^/]+_test)\.py$/;
const JS_TEST = /(^|\/)[^/]+\.(test|spec)\.(ts|tsx|js|jsx|mjs|cjs)$/;
// What a test that opens a database does, not what a comment or docstring says about one: it reads
// the URL from the environment, or builds an engine or connection.
const DB_MARKERS = [
  /(environ(\.get)?\s*[[(]|getenv\s*\()\s*["']\w*TEST_DATABASE_URL/,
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
  const add = (rule, why) => violations.push({ rule, project, file, why, py: isPy });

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

// Markdown that names an old test path misleads the next reader (and the next AI session).
const STALE_DOC = /\btests\/(unit|integration)\/|\bint-tests?\//;
for (const file of tracked) {
  if (!file.endsWith(".md")) continue;
  if (file.startsWith("docs/superpowers/") || file === "docs/testing-standard.md") continue;
  if (file.includes("node_modules/") || file.startsWith(".claude/skills/github-security-fixer/")) continue;
  const hit = STALE_DOC.exec(readFileSync(join(ROOT, file), "utf8"));
  if (hit) violations.push({ rule: "stale-doc", project: projectOf(file), file, why: `names an old test path (${hit[0]}); see docs/testing-standard.md`, py: true });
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
else console.log(`\nStandard: docs/testing-standard.md. ${STRICT ? "Failing (--strict)." : STRICT_PY && violations.some((v) => v.py) ? "Failing (--strict-py)." : "Report only (add --strict to fail)."}`);

const fail = (STRICT && violations.length > 0) || (STRICT_PY && violations.some((v) => v.py));
process.exit(fail ? 1 : 0);
