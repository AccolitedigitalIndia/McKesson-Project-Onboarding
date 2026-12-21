import { readdirSync, readFileSync, statSync } from "node:fs";
import { execSync } from "node:child_process";
import { join, resolve } from "node:path";

const ROOT = resolve(import.meta.dirname ?? ".", "..");

function findPyprojectFiles(dir) {
  const results = [];
  let entries;
  try {
    entries = readdirSync(dir);
  } catch {
    return results;
  }
  for (const entry of entries) {
    const full = join(dir, entry);
    if (
      entry === "node_modules" ||
      entry === ".venv" ||
      entry === "__pycache__"
    )
      continue;
    try {
      const stat = statSync(full);
      if (stat.isDirectory()) {
        results.push(...findPyprojectFiles(full));
      } else if (
        entry === "pyproject.toml" &&
        full !== join(ROOT, "pyproject.toml")
      ) {
        results.push(full);
      }
    } catch {
      // skip
    }
  }
  return results;
}

const allPyprojectFiles = findPyprojectFiles(ROOT);

// WINIT_PYTHON_ONLY limits the install to the projects a job needs (CI sets it per job): a comma-separated list
// of project folders relative to the repository root, or "none" to install nothing. Unset, empty or "all" installs
// every project, as before. A folder that is not a Python project is an error, so a typo cannot skip an install.
const only = (process.env.WINIT_PYTHON_ONLY ?? "").trim();
let pyprojectFiles = allPyprojectFiles;
if (only === "none") {
  pyprojectFiles = [];
} else if (only !== "" && only !== "all") {
  const wanted = only
    .split(",")
    .map((entry) => entry.trim().replace(/\/+$/, ""))
    .filter(Boolean);
  const byFolder = new Map(
    allPyprojectFiles.map((file) => [
      resolve(file, "..").slice(ROOT.length + 1).replaceAll("\\", "/"),
      file,
    ]),
  );
  const unknown = wanted.filter((folder) => !byFolder.has(folder));
  if (unknown.length > 0) {
    console.error(`WINIT_PYTHON_ONLY names no Python project: ${unknown.join(", ")}`);
    process.exit(1);
  }
  pyprojectFiles = wanted.map((folder) => byFolder.get(folder));
}
let failed = false;

for (const pyproject of pyprojectFiles) {
  const dir = resolve(pyproject, "..");
  console.log(`Installing: ${dir}`);
  try {
    // An optional `engine` group (local rule engine) is installed for development and CI; images use --only main.
    const withEngine = /^\[tool\.poetry\.group\.engine\]/m.test(readFileSync(pyproject, "utf8"))
      ? " --with engine"
      : "";
    execSync(`poetry install --no-interaction${withEngine}`, {
      cwd: dir,
      stdio: "inherit",
    });
  } catch {
    console.error(`Failed: ${dir}`);
    failed = true;
  }
}

if (failed) {
  process.exit(1);
} else {
  console.log(`${pyprojectFiles.length} of ${allPyprojectFiles.length} Python packages installed.`);
}
