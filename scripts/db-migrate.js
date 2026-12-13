// Applies the database migrations (packages/python/mckesson-onboard-db) to the
// database in DATABASE_URL.
//
//   node scripts/db-migrate.js                  fails when DATABASE_URL is not set   (pnpm db:migrate)
//   node scripts/db-migrate.js --if-configured  skips quietly when it is not set     (pnpm db:migrate:auto,
//                                               run by pnpm dev, pnpm build and pnpm winit)
//
// DATABASE_URL comes from the environment, or from apps/mckesson-onboard-bff-customer/.env (the
// same place the API reads it). The URL is never printed: it holds a password.
//
// This is developer tooling. A deployed environment applies its migrations as a release step (the
// migrate Job), so two guards stop it from touching a shared database by accident:
//   - it only migrates a database on this machine (localhost, 127.0.0.1, ::1, host.docker.internal)
//     unless DB_MIGRATE_ALLOW_REMOTE=1;
//   - it refuses when ENVIRONMENT says production, unless DB_MIGRATE_ALLOW_PRODUCTION=1.
import { execSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";

const ROOT = resolve(import.meta.dirname ?? ".", "..");
const MODULE_DIR = join(ROOT, "packages", "python", "db");
const ENV_FILE = join(ROOT, "apps", "bff-customer", ".env");
const ifConfigured = process.argv.includes("--if-configured");
const LOCAL_HOSTS = new Set(["localhost", "127.0.0.1", "::1", "[::1]", "host.docker.internal"]);

// The value of KEY in a dotenv-style file: handles `export KEY=...`, quoted values (anything after
// the closing quote, such as a comment, is ignored) and trailing ` # comments` on bare values.
function valueFromEnvFile(path, key) {
  if (!existsSync(path)) return "";
  for (const raw of readFileSync(path, "utf8").split(/\r?\n/)) {
    const line = raw.trim().replace(/^export\s+/, "");
    if (!line || line.startsWith("#")) continue;
    const eq = line.indexOf("=");
    if (eq < 1 || line.slice(0, eq).trim() !== key) continue;
    const value = line.slice(eq + 1).trim();
    const quote = value[0];
    if (quote === '"' || quote === "'") {
      const end = value.indexOf(quote, 1);
      return end === -1 ? value.slice(1) : value.slice(1, end);
    }
    return value.replace(/\s+#.*$/, "").trim();
  }
  return "";
}

function parseTarget(url) {
  try {
    const u = new URL(url);
    return { host: u.hostname.toLowerCase(), label: `${u.hostname}:${u.port || "5432"}${u.pathname}` };
  } catch {
    return { host: "", label: "the configured database" };
  }
}

function refuse(message) {
  console.error(`db-migrate: refusing to migrate ${target.label}: ${message}`);
  process.exit(1);
}

const url = (process.env.DATABASE_URL ?? "").trim() || valueFromEnvFile(ENV_FILE, "DATABASE_URL");

if (!url) {
  if (ifConfigured) {
    console.log(
      "db-migrate: DATABASE_URL is not set, skipping migrations (the API uses in-memory data). " +
        "Set it in the environment or in apps/mckesson-onboard-bff-customer/.env, or run `pnpm db:migrate`.",
    );
    process.exit(0);
  }
  console.error(
    "db-migrate: DATABASE_URL is not set. Set it in the environment or in apps/mckesson-onboard-bff-customer/.env.",
  );
  process.exit(1);
}

const target = parseTarget(url);
const environment = (process.env.ENVIRONMENT || valueFromEnvFile(ENV_FILE, "ENVIRONMENT") || "").toLowerCase();

if (["production", "prod"].includes(environment) && process.env.DB_MIGRATE_ALLOW_PRODUCTION !== "1") {
  refuse(
    `ENVIRONMENT is "${environment}". Production migrations run as a release step. ` +
      "Set DB_MIGRATE_ALLOW_PRODUCTION=1 to override.",
  );
}

const isLocal = LOCAL_HOSTS.has(target.host) || target.host.endsWith(".localhost");
if (!isLocal && process.env.DB_MIGRATE_ALLOW_REMOTE !== "1") {
  refuse(
    target.host
      ? "it is not a database on this machine, and this command is meant for local development. " +
          "Set DB_MIGRATE_ALLOW_REMOTE=1 if you really mean to migrate it."
      : "the host in DATABASE_URL could not be read, so it cannot be shown to be a local database.",
  );
}

console.log(`db-migrate: applying migrations to ${target.label}`);
try {
  execSync("poetry run alembic upgrade head", {
    cwd: MODULE_DIR,
    stdio: "inherit",
    env: { ...process.env, DATABASE_URL: url },
  });
} catch {
  console.error("db-migrate: migrations failed (see the output above).");
  process.exit(1);
}
console.log("db-migrate: database is up to date.");
