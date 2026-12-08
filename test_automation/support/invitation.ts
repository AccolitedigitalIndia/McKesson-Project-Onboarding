import { request, type APIRequestContext, type APIResponse } from "@playwright/test";
import { withFreedSlot } from "./okta-slots";
import { environment, invitationApiKey, invitationData, urls } from "./test-data";

// Calls to the invitation service (services/invitation-service): invite a
// person to a customer tenant (Okta then emails them an activation link) or
// re-send that email.
//
// On a deployed target the ingress allows 2 requests per second per IP on
// /invitationService and answers above that with nginx's own 503 page. That
// is a pause, not a failure of the service, so it is retried here.

export const INVITE = "/invitationService";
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

/** POST with a short wait-and-retry when the ingress rate limit answers. */
export async function post(
  api: APIRequestContext,
  path: string,
  data: unknown,
): Promise<APIResponse> {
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
): Promise<{ uid: string; email: string; status: string }> {
  // A full Okta org (10 users on QA) answers 502: free the slots with the clean-up and try again.
  return withFreedSlot(async () => {
    const api = await invitationApi();
    try {
      const res = await post(api, INVITE, { email, tenant_code: tenantCode, is_primary: true });
      if (res.status() !== 201) {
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
    if (res.status() !== 200) return { httpStatus: res.status() };
    const body = (await res.json()) as { status: string; password_changed: string | null };
    return { httpStatus: 200, status: body.status, passwordChanged: body.password_changed };
  } finally {
    await api.dispose();
  }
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
