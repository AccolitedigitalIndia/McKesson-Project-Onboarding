import { readdirSync, statSync } from "node:fs";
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

const pyprojectFiles = findPyprojectFiles(ROOT);
let failed = false;

for (const pyproject of pyprojectFiles) {
  const dir = resolve(pyproject, "..");
  console.log(`Installing: ${dir}`);
  try {
    execSync("poetry install --no-interaction", {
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
  console.log(`All ${pyprojectFiles.length} Python packages installed.`);
}
