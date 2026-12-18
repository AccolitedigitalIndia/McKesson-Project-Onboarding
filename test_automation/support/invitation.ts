import { config } from "./config";
import { request, type APIRequestContext, type APIResponse } from "@playwright/test";
import { checkBeforeFirstInvite } from "./mailbox";
import { withFreedSlot } from "./okta-slots";
import { environment, invitationApiKey, invitationData, urls } from "./test-data";

// Calls to the invitation service (services/mckesson-onboard-invitation-service): invite a
// person to a customer tenant (Okta then emails them an activation link) or
// re-send that email.
//
// On a deployed target the ingress allows 2 requests per second per IP on
// /invitationService and answers above that with nginx's own 503 page. That
// is a pause, not a failure of the service, so it is retried here.

export const INVITE = "/invitationService";

/**
 * What POST /invitationService answers when it takes an invitation. Until dev's MPL-971 change (QA
 * before its redeploy) it answered 201 with the user; since then it answers 202
 * {"status": "accepted"} and tells nothing about the person. Both are accepted here.
 */
export const INVITE_ACCEPTED = [201, 202];

/** Checks the body of an accepted invitation, whichever API version answered. */
export function expectInvitationBody(
  status: number,
  body: Record<string, unknown>,
  email: string,
): void {
  if (status === 202) {
    // The new answer is the same for every address and carries nothing about the person.
    if (JSON.stringify(body) !== JSON.stringify({ status: "accepted" })) {
      throw new Error(`202 body should be {"status":"accepted"}: ${JSON.stringify(body)}`);
    }
    return;
  }
  if (body.email !== email || body.status !== "invited") {
    throw new Error(`201 body should be the invited user: ${JSON.stringify(body)}`);
  }
}
export const RESEND = "/invitationService/resend";

export async function invitationApi(apiKey: string = invitationApiKey): Promise<APIRequestContext> {
  return request.newContext({
    baseURL: urls.invitation,
    ignoreHTTPSErrors: environment.ignoreHttpsErrors,
    extraHTTPHeaders: apiKey ? { "X-API-Key": apiKey } : {},
  });
}

function rateLimited(res: APIResponse): boolean {
  return res.status() === 503 && !(res.headers()["content-type"] ?? "").includes("json");
}

/**
 * POST with a short wait-and-retry when the ingress rate limit answers. Before the first invitation
 * of a new test address (support/mailbox.ts) it checks that Okta and the database do not know it.
 */
export async function post(
  api: APIRequestContext,
  path: string,
  data: unknown,
): Promise<APIResponse> {
  if (path === INVITE) await checkBeforeFirstInvite((data as { email?: unknown } | null)?.email);
  for (let attempt = 1; ; attempt++) {
    const res = await api.post(path, { data });
    if (!rateLimited(res) || attempt === 4) return res;
    await new Promise((r) => setTimeout(r, 1200 * attempt));
  }
}

/** Invites `email` to the customer tenant and checks the answer. Returns the body. */
export async function inviteCustomer(
  email: string,
  tenantCode = invitationData.customerTenantCode,
): Promise<Record<string, unknown>> {
  // A full Okta org (10 users on QA) answers 502: free the slots with the clean-up and try again.
  return withFreedSlot(async () => {
    const api = await invitationApi();
    try {
      const res = await post(api, INVITE, { email, tenant_code: tenantCode, is_primary: true });
      if (!INVITE_ACCEPTED.includes(res.status())) {
        throw new Error(
          `invitation for a new address answered ${res.status()}: ${await res.text()}`,
        );
      }
      return await res.json();
    } finally {
      await api.dispose();
    }
  });
}

// Okta's view of an account (read only): status, when the password last
// changed, and the Okta user id. 404 when Okta has no user for the address.
export const RECOVERY_STATE = "/invitationService/recovery-state";

export interface OktaAccountState {
  httpStatus: number;
  /** Okta's user status (STAGED, PROVISIONED, ACTIVE, ...); undefined on 404. */
  status?: string;
  passwordChanged?: string | null;
}

/** Reads Okta's state for `email` through the invitation service. */
export async function oktaAccountState(email: string): Promise<OktaAccountState> {
  const api = await invitationApi();
  try {
    const res = await post(api, RECOVERY_STATE, { email });
    if (res.status() !== 200) return (await oktaAccountStateFromOkta(email)) ?? { httpStatus: res.status() };
    const body = (await res.json()) as { status: string; password_changed: string | null };
    return { httpStatus: 200, status: body.status, passwordChanged: body.password_changed };
  } finally {
    await api.dispose();
  }
}

/**
 * The same state read straight from Okta with the admin API token (OKTA_ADMIN_API_TOKEN), used when
 * the service's own read fails (QA, MPL-1057: it answers 502 for a user looked up by login). The
 * callers check Okta's state, not the service's read, so they still run; null without a token.
 */
async function oktaAccountStateFromOkta(email: string): Promise<OktaAccountState | null> {
  const token = config.okta.adminToken;
  if (!token) return null;
  const org = config.okta.orgUrl;
  const res = await fetch(`${org}/api/v1/users/${encodeURIComponent(email)}`, {
    headers: { Authorization: `SSWS ${token}`, Accept: "application/json" },
  });
  if (res.status === 404) return { httpStatus: 404 };
  if (res.status !== 200) return null;
  const u = (await res.json()) as { status: string; passwordChanged: string | null };
  return { httpStatus: 200, status: u.status, passwordChanged: u.passwordChanged };
}

/** Re-sends the activation email to a pending person. */
export async function resendInvitation(email: string): Promise<void> {
  const api = await invitationApi();
  try {
    const res = await post(api, RESEND, { email });
    if (res.status() !== 200) {
      throw new Error(`re-send answered ${res.status()}: ${await res.text()}`);
    }
  } finally {
    await api.dispose();
  }
}
