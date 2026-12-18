// Frees Okta user slots in the QA org by removing the users the E2E suite and
// the QA runs created. The QA org (integrator-9693938) allows only 10 users, and
// once it is full every invitation fails with 502 "Okta request failed".
//
// What it removes: users whose login is a test address of this suite and whose
// status is one that takes a slot: ACTIVE (and RECOVERY, PASSWORD_EXPIRED,
// LOCKED_OUT), PROVISIONED (invited, not yet activated), STAGED, SUSPENDED.
// Test addresses are:
//   - a plus-alias of a protected person, e.g. ankur.siddharth+e2e-inv-1@bounteous.com
//     (the QA org accepts only @bounteous.com invitees, so test users are aliases; the suite's
//     own are +e2e-…, made by support/mailbox.ts);
//   - the older pattern qa-invite+<n>@example.com / @example.invalid.
// In Okta a user is removed in two calls: deactivate, then delete.
//
// Never removes: an address in PROTECTED_LOGINS (the real people), any other
// @bounteous.com login that is not a plus-alias, any @mckesson.com login, any
// user holding an Okta admin role, or anything that does not match a test pattern.
//
// When: only when the org's users in those statuses reach OKTA_CLEANUP_AT
// (default 8 of OKTA_USER_LIMIT, default 10), unless --force is given.
//
// Run by hand (from test_automation/):
//   npm run okta:cleanup              dry run: lists what would be removed
//   npm run okta:cleanup -- --apply   removes them (when the threshold is reached)
//   npm run okta:cleanup -- --apply --force   removes them whatever the count
//   add --e2e-only to touch only the suite's own +e2e- aliases
// It also runs before every suite run on a deployed target (support/global-setup.ts)
// when OKTA_ADMIN_API_TOKEN is set, and after it (support/global-teardown.ts, +e2e- aliases
// only, whatever the count); OKTA_CLEANUP=off turns both off.
//
// Needs OKTA_ADMIN_API_TOKEN (an Okta API token of a QA-org admin) in
// test_automation/.env. The token is never printed or written anywhere.
//
// Self-contained (node: imports only) so Node can run it directly.
import { config } from "./config.ts";

const COUNTED_STATUSES = [
  "ACTIVE",
  "RECOVERY",
  "PASSWORD_EXPIRED",
  "LOCKED_OUT",
  "PROVISIONED",
  "STAGED",
  "SUSPENDED",
];

// The real people in the QA org: never removed, whatever else matches. Their
// plus-aliases (name+tag@bounteous.com) are the suite's test users and can be removed.
const PROTECTED_LOGINS = new Set([
  "ankur.siddharth@bounteous.com",
  "nikhil.rawat@bounteous.com",
  "saiman.qureshi@bounteous.com",
  "udhaya.s@bounteous.com",
]);
const PROTECTED_DOMAINS = [/@mckesson\.com$/i];
const COMPANY_DOMAIN = /@bounteous\.com$/i;

/** The part before "@" of each protected login, e.g. "ankur.siddharth". */
const ALIAS_BASES = [...PROTECTED_LOGINS].map((l) => l.split("@")[0]);

interface OktaUser {
  id: string;
  status: string;
  created: string;
  profile: { login: string };
}

export interface CleanupOptions {
  apply: boolean;
  force?: boolean;
  /**
   * Keep test users created less than this many minutes ago. Used by the clean-up that runs
   * in the middle of a suite run (support/okta-slots.ts), so it never removes the customer
   * another spec is still using. Before a run starts nothing is in use: leave it unset.
   */
  keepNewerThanMinutes?: number;
  /**
   * Remove only aliases whose tag starts with this (e.g. "e2e-": the suite's own test users), and
   * leave other aliases, such as one made by hand for a manual retest. Used at the end of a run.
   */
  onlyTagPrefix?: string;
  log?: (line: string) => void;
}

export interface CleanupResult {
  counted: number;
  threshold: number;
  limit: number;
  triggered: boolean;
  candidates: { login: string; status: string; created: string }[];
  removed: string[];
  skipped: { login: string; reason: string }[];
  failed: { login: string; error: string }[];
}

function settings() {
  const { orgUrl, adminToken: token, userLimit: limit, cleanupAt: threshold } = config.okta;
  return { orgUrl, token, limit, threshold };
}

/** True when the cleanup can run (an admin token is configured). */
export function oktaCleanupConfigured(): boolean {
  return !!config.okta.adminToken;
}

function escapeRegex(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function testPatterns(onlyTagPrefix?: string): RegExp[] {
  const tag = onlyTagPrefix ? `${escapeRegex(onlyTagPrefix.toLowerCase())}[a-z0-9._-]*` : "[a-z0-9._-]+";
  const patterns = ALIAS_BASES.map(
    (base) => new RegExp(`^${escapeRegex(base)}\\+${tag}@bounteous\\.com$`, "i"),
  );
  if (!onlyTagPrefix) patterns.push(/^qa-invite\+[0-9]+@example\.(com|invalid)$/i);
  return patterns;
}

function protectedReason(login: string): string | null {
  if (PROTECTED_LOGINS.has(login.toLowerCase())) return "on the protected list";
  if (PROTECTED_DOMAINS.some((d) => d.test(login))) return "company domain";
  // A company address is only a test user when it is a plus-alias.
  if (COMPANY_DOMAIN.test(login) && !login.split("@")[0].includes("+")) return "company account";
  return null;
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

async function okta(path: string, init: RequestInit = {}): Promise<Response> {
  const { orgUrl, token } = settings();
  const url = path.startsWith("http") ? path : `${orgUrl}${path}`;
  for (let attempt = 1; ; attempt++) {
    const res = await fetch(url, {
      ...init,
      headers: {
        Accept: "application/json",
        "Content-Type": "application/json",
        Authorization: `SSWS ${token}`,
        ...(init.headers ?? {}),
      },
    });
    if (res.status !== 429 || attempt === 4) return res;
    // Wait until Okta's rate-limit window resets (header in epoch seconds).
    const reset = Number(res.headers.get("x-rate-limit-reset") ?? 0) * 1000;
    await sleep(Math.min(Math.max(reset - Date.now(), 1000), 60_000));
  }
}

async function failure(res: Response, what: string): Promise<Error> {
  let summary = "";
  try {
    const body = (await res.json()) as { errorCode?: string; errorSummary?: string };
    summary = `${body.errorCode ?? ""} ${body.errorSummary ?? ""}`.trim();
  } catch {
    // no JSON body
  }
  return new Error(`${what}: HTTP ${res.status}${summary ? ` (${summary})` : ""}`);
}

/** All users matching an Okta search expression, following the Link: next pages. */
async function searchUsers(search: string): Promise<OktaUser[]> {
  const users: OktaUser[] = [];
  let next: string | null = `/api/v1/users?limit=200&search=${encodeURIComponent(search)}`;
  while (next) {
    const res = await okta(next);
    if (!res.ok) throw await failure(res, "listing Okta users");
    users.push(...((await res.json()) as OktaUser[]));
    const link = res.headers.get("link") ?? "";
    next = /<([^>]+)>;\s*rel="next"/.exec(link)?.[1] ?? null;
  }
  return users;
}

async function hasAdminRole(userId: string): Promise<boolean> {
  const res = await okta(`/api/v1/users/${userId}/roles`);
  if (!res.ok) throw await failure(res, "reading the user's admin roles");
  return ((await res.json()) as unknown[]).length > 0;
}

async function removeUser(user: OktaUser): Promise<void> {
  // Deactivate first (a user must be DEPROVISIONED before it can be deleted).
  if (user.status !== "DEPROVISIONED") {
    const res = await okta(`/api/v1/users/${user.id}/lifecycle/deactivate?sendEmail=false`, {
      method: "POST",
    });
    if (!res.ok) throw await failure(res, "deactivating");
  }
  const res = await okta(`/api/v1/users/${user.id}?sendEmail=false`, { method: "DELETE" });
  if (!res.ok && res.status !== 404) throw await failure(res, "deleting");
}

export async function cleanupOktaTestUsers(options: CleanupOptions): Promise<CleanupResult> {
  const log = options.log ?? ((line: string) => console.log(line));
  const { token, orgUrl, limit, threshold } = settings();
  if (!token) {
    throw new Error("OKTA_ADMIN_API_TOKEN is not set (test_automation/.env): nothing was checked");
  }

  const statusFilter = COUNTED_STATUSES.map((s) => `status eq "${s}"`).join(" or ");
  const counted = (await searchUsers(statusFilter)).length;
  const triggered = options.force === true || counted >= threshold;
  log(`Okta ${orgUrl}: ${counted} users take a slot (limit ${limit}, clean-up from ${threshold}).`);

  const patterns = testPatterns(options.onlyTagPrefix);
  const prefixes = [
    ...(options.onlyTagPrefix ? [] : ["qa-invite+"]),
    ...ALIAS_BASES.map((b) => `${b}+${options.onlyTagPrefix ?? ""}`),
  ];
  const seen = new Map<string, OktaUser>();
  for (const prefix of prefixes) {
    for (const u of await searchUsers(`profile.login sw "${prefix}"`)) seen.set(u.id, u);
  }

  const result: CleanupResult = {
    counted,
    threshold,
    limit,
    triggered,
    candidates: [],
    removed: [],
    skipped: [],
    failed: [],
  };
  for (const user of seen.values()) {
    const login = user.profile.login;
    if (!COUNTED_STATUSES.includes(user.status)) continue;
    const reason = protectedReason(login);
    if (reason) {
      result.skipped.push({ login, reason });
      continue;
    }
    if (!patterns.some((p) => p.test(login))) {
      result.skipped.push({ login, reason: "not a test address" });
      continue;
    }
    const keepMs = (options.keepNewerThanMinutes ?? 0) * 60_000;
    if (keepMs > 0 && Date.now() - Date.parse(user.created) < keepMs) {
      result.skipped.push({ login, reason: "created a moment ago (may be in use by this run)" });
      continue;
    }
    if (await hasAdminRole(user.id)) {
      result.skipped.push({ login, reason: "holds an Okta admin role" });
      continue;
    }
    result.candidates.push({ login, status: user.status, created: user.created });
  }
  result.candidates.sort((a, b) => a.created.localeCompare(b.created));

  log(`${result.candidates.length} test users can be removed:`);
  for (const c of result.candidates)
    log(`  ${c.status.padEnd(12)} ${c.created.slice(0, 16)}  ${c.login}`);
  for (const s of result.skipped) log(`  kept: ${s.login} (${s.reason})`);

  if (!triggered) {
    log(
      `Below the threshold (${counted} < ${threshold}): nothing removed. Use --force to clean anyway.`,
    );
    return result;
  }
  if (!options.apply) {
    log("Dry run: nothing removed. Add --apply to remove them.");
    return result;
  }

  for (const c of result.candidates) {
    const user = [...seen.values()].find((u) => u.profile.login === c.login)!;
    try {
      await removeUser(user);
      result.removed.push(c.login);
      log(`  removed: ${c.login}`);
    } catch (err) {
      result.failed.push({ login: c.login, error: (err as Error).message });
      log(`  FAILED: ${c.login}: ${(err as Error).message}`);
    }
  }
  log(`Removed ${result.removed.length}, failed ${result.failed.length}.`);
  return result;
}

// CLI: node --import ./support/env.ts support/okta-cleanup.ts [--apply] [--force]
const invokedDirectly =
  typeof process.argv[1] === "string" && /okta-cleanup\.ts$/.test(process.argv[1]);
if (invokedDirectly) {
  const args = new Set(process.argv.slice(2));
  cleanupOktaTestUsers({
    apply: args.has("--apply"),
    force: args.has("--force"),
    onlyTagPrefix: args.has("--e2e-only") ? "e2e-" : undefined,
  })
    .then((r) => {
      process.exitCode = r.failed.length ? 1 : 0;
    })
    .catch((err: Error) => {
      console.error(`Okta clean-up failed: ${err.message}`);
      process.exitCode = 1;
    });
}
