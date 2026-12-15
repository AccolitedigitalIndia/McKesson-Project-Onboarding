import { config } from "./config";
import { cleanupOktaTestUsers, oktaCleanupConfigured } from "./okta-cleanup";
import { environment } from "./test-data";

// Keeps the Okta user limit (10 in the QA org) from breaking a run. A suite that creates real
// customers calls ensureOktaSlot() just before it does: when the org's users reach the clean-up
// threshold (OKTA_CLEANUP_AT, default 8) the suite's own test users are removed first, using
// support/okta-cleanup.ts. When Okta still refuses because the org is full (the invitation
// service answers 502 "Okta request failed"), withFreedSlot() cleans up regardless of the count
// and tries once more.
//
// Users created in the last 30 minutes are never removed here: another spec of the same run may
// still be using them. (support/global-setup.ts cleans before the run starts, with no such
// limit.) Needs OKTA_ADMIN_API_TOKEN; without it, or with OKTA_CLEANUP=off, or locally, nothing
// is done and the run behaves as before.

const KEEP_MINUTES = 30;
const CHECK_EVERY_MS = 30_000;

let lastCheck = 0;
let lastFree = Number.POSITIVE_INFINITY;

function enabled(): boolean {
  return !environment.startServers && oktaCleanupConfigured() && !config.okta.cleanupOff;
}

/**
 * Makes sure `needed` Okta user slots are free, removing old test users when the org is
 * filling up. Never throws: a failed clean-up is reported and the run goes on.
 */
export async function ensureOktaSlot(needed = 1, { force = false } = {}): Promise<void> {
  if (!enabled()) return;
  // Several specs ask in a row: one look at Okta every 30 s is enough while there is room.
  if (!force && Date.now() - lastCheck < CHECK_EVERY_MS && lastFree >= needed) {
    lastFree -= needed;
    return;
  }
  try {
    const result = await cleanupOktaTestUsers({
      apply: true,
      force,
      keepNewerThanMinutes: KEEP_MINUTES,
      log: () => {},
    });
    lastCheck = Date.now();
    lastFree = result.limit - (result.counted - result.removed.length);
    if (result.removed.length > 0) {
      console.log(
        `[okta-slots] ${result.counted} of ${result.limit} Okta users were in use: removed ${result.removed.length} old test users.`,
      );
    }
    if (result.failed.length > 0) {
      console.warn(`[okta-slots] could not remove ${result.failed.length} test users`);
    }
    if (lastFree < needed) {
      console.warn(
        `[okta-slots] only ${lastFree} of ${result.limit} Okta slots are free (${needed} needed); the rest belong to people who are not test users or to this run.`,
      );
    }
    lastFree -= needed;
  } catch (err) {
    console.warn(`[okta-slots] clean-up skipped: ${(err as Error).message}`);
  }
}

/** True when an error or answer says Okta refused because the org has no free user slot. */
export function looksLikeOktaFull(text: string): boolean {
  return /\b502\b|Okta request failed|okta_request_failed|okta_unavailable|E0000(?:2|3)\d\d|user limit|licen[cs]e/i.test(
    text,
  );
}

/**
 * Runs `create` (something that adds a user to Okta). If Okta is full, cleans up once, whatever
 * the count, and runs it again.
 */
export async function withFreedSlot<T>(create: () => Promise<T>): Promise<T> {
  await ensureOktaSlot();
  try {
    return await create();
  } catch (err) {
    if (!enabled() || !looksLikeOktaFull((err as Error).message)) throw err;
    await ensureOktaSlot(1, { force: true });
    return create();
  }
}
