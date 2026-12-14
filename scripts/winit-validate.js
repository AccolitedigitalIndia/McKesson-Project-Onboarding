import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, resolve } from "node:path";

const ROOT = resolve(import.meta.dirname ?? ".", "..");
const SCOPED_IMPORT_RE = /['"](@(?:onboard|mckesson)\/[\w-]+)['"]/g;

function findSourceFiles(dir, exts = [".ts", ".tsx", ".js", ".jsx"]) {
  const results = [];
  let entries;
  try {
    entries = readdirSync(dir);
  } catch {
    return results;
  }
  for (const entry of entries) {
    const full = join(dir, entry);
    if (entry === "node_modules" || entry === "dist" || entry === ".turbo")
      continue;
    try {
      const stat = statSync(full);
      if (stat.isDirectory()) {
        results.push(...findSourceFiles(full, exts));
      } else if (exts.some((e) => entry.endsWith(e))) {
        results.push(full);
      }
    } catch {
      // skip
    }
  }
  return results;
}

function getPackageDeps(pkgJsonPath) {
  try {
    const pkg = JSON.parse(readFileSync(pkgJsonPath, "utf-8"));
    return {
      ...pkg.dependencies,
      ...pkg.devDependencies,
    };
  } catch {
    return {};
  }
}

function findNearestPackageJson(filePath) {
  let dir = resolve(filePath, "..");
  while (dir !== "/") {
    const candidate = join(dir, "package.json");
    try {
      statSync(candidate);
      return candidate;
    } catch {
      dir = resolve(dir, "..");
    }
  }
  return null;
}

const errors = [];
const sourceFiles = [
  ...findSourceFiles(join(ROOT, "apps")),
  ...findSourceFiles(join(ROOT, "services")),
  ...findSourceFiles(join(ROOT, "packages")),
];

for (const file of sourceFiles) {
  const content = readFileSync(file, "utf-8");
  let match;
  SCOPED_IMPORT_RE.lastIndex = 0;
  while ((match = SCOPED_IMPORT_RE.exec(content)) !== null) {
    const importedPkg = match[1];
    const pkgJson = findNearestPackageJson(file);
    if (!pkgJson) continue;
    const deps = getPackageDeps(pkgJson);
    if (!(importedPkg in deps)) {
      errors.push(`${file}: imports ${importedPkg} but it's not in ${pkgJson}`);
    }
  }
}

if (errors.length > 0) {
  console.error("Import validation errors:");
  for (const e of errors) console.error(`  ${e}`);
  process.exit(1);
} else {
  console.log("All @mckesson/ and @mckesson/ imports are declared in package.json.");
}
