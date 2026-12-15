import { config } from "./config";
import { execFileSync } from "node:child_process";
import { fileURLToPath } from "node:url";
import { cleanupOktaTestUsers, oktaCleanupConfigured } from "./okta-cleanup";
import { authData, databaseUrl, dbEnabled, environment } from "./test-data";

// Database mode only (E2E_DB=true): put the data the specs rely on into the
// database before any test runs. Both steps use the repo's own scripts and
// are safe to re-run:
//   1. seed_customers.py: upserts the fixture customers (customers.json).
//   2. link_user.py: pre-registers each test customer's email for its
//      customer (a customer_users invite); the first sign-in binds it.
// Migrations are not run here: run `pnpm db:migrate` once beforehand.

const BFF_CUSTOMER_DIR = fileURLToPath(new URL("../../apps/mckesson-onboard-bff-customer/", import.meta.url));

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

// Deployed target only: free Okta user slots before the specs invite anyone.
// The QA org allows 10 users; support/okta-cleanup.ts removes the suite's own
// test users once the org reaches OKTA_CLEANUP_AT (default 8). Needs
// OKTA_ADMIN_API_TOKEN; OKTA_CLEANUP=off skips it. A failed clean-up is
// reported but does not stop the run.
async function freeOktaSlots(): Promise<void> {
  if (environment.startServers || !oktaCleanupConfigured() || config.okta.cleanupOff) {
    return;
  }
  try {
    await cleanupOktaTestUsers({
      apply: true,
      log: (line) => console.log(`[okta-cleanup] ${line}`),
    });
  } catch (err) {
    console.warn(`[okta-cleanup] skipped: ${(err as Error).message}`);
  }
}

export default async function globalSetup(): Promise<void> {
  await freeOktaSlots();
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
