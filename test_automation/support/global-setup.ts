import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { authData, databaseUrl, dbEnabled } from "./test-data";

// Database mode only (E2E_DB=true): put the data the specs rely on into the
// database before any test runs. Both steps use the repo's own scripts and
// are safe to re-run:
//   1. seed_customers.py: upserts the fixture customers (customers.json).
//   2. link_user.py: pre-registers each test customer's email for its
//      customer (a customer_users invite); the first sign-in binds it.
// Migrations are not run here: run `pnpm db:migrate` once beforehand.

const BFF_CUSTOMER_DIR = fileURLToPath(new URL("../../apps/bff-customer/", import.meta.url));

// `poetry` if it is on PATH, else `python -m poetry`.
function poetry(args: string[], env: NodeJS.ProcessEnv): void {
  const opts = { cwd: BFF_CUSTOMER_DIR, env, stdio: "inherit" as const, shell: false };
  try {
    execFileSync("poetry", args, opts);
  } catch (err) {
    if ((err as NodeJS.ErrnoException).code !== "ENOENT") throw err;
    execFileSync("python", ["-m", "poetry", ...args], opts);
  }
}

export default function globalSetup(): void {
  if (!dbEnabled) return;
  const env = { ...process.env, DATABASE_URL: databaseUrl() };
  const { apiDemo, linked, pendingInvite } = authData.customer;

  poetry(["run", "python", "scripts/seed_customers.py"], env);
  for (const user of [apiDemo, linked, pendingInvite]) {
    poetry(
      [
        "run",
        "python",
        "scripts/link_user.py",
        "--email",
        user.email,
        "--customer",
        user.customerId,
        "--role",
        "owner",
      ],
      env,
    );
  }
}
