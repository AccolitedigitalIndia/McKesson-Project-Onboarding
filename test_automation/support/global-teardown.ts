import { config } from "./config";
import { cleanupOktaTestUsers, oktaCleanupConfigured } from "./okta-cleanup";
import { environment } from "./test-data";

// Deployed target only: after the run, give back the Okta slots this suite used. The QA org allows
// 10 users and 4 are real people, so test users must not pile up between runs. Removes only the
// suite's own +e2e- aliases (support/mailbox.ts), whatever the count; an alias made by hand for a
// manual retest, and the real people, are left alone. Needs OKTA_ADMIN_API_TOKEN; OKTA_CLEANUP=off
// skips it. A failed clean-up is reported but does not fail the run.
export default async function globalTeardown(): Promise<void> {
  if (environment.startServers || !oktaCleanupConfigured() || config.okta.cleanupOff) return;
  try {
    const r = await cleanupOktaTestUsers({
      apply: true,
      force: true,
      onlyTagPrefix: "e2e-",
      log: () => {},
    });
    console.log(
      `[okta-cleanup] end of run: removed ${r.removed.length} test users` +
        (r.failed.length ? `, ${r.failed.length} could not be removed` : "") +
        ` (${r.counted - r.removed.length} of ${r.limit} Okta slots now in use).`,
    );
  } catch (err) {
    console.warn(`[okta-cleanup] end of run: skipped: ${(err as Error).message}`);
  }
}
