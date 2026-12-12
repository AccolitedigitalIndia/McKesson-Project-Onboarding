import { getEnv } from "@mckesson/api-types";
import { SIGN_IN_URL } from "./signInUrl";

function urlCheckContext() {
  const env = (import.meta as unknown as { env?: { PROD?: boolean } }).env;
  return {
    production: Boolean(env?.PROD),
    staffOrigin: typeof window !== "undefined" ? window.location.origin : undefined,
  };
}

// The customer app hosts the shared email screen (0.1), the sign-in failure
// screen (1.10) and the signed-out screen (1.9b).
function customerAppUrl(): string {
  const context = urlCheckContext();
  // Required in production builds: a localhost default would send staff nowhere.
  const raw = context.production
    ? getEnv("VITE_CUSTOMER_APP_URL")
    : getEnv("VITE_CUSTOMER_APP_URL", "http://localhost:5173");
  return checkCustomerAppUrl(raw, context);
}

/** Validates VITE_CUSTOMER_APP_URL and returns its origin (exported for tests). */
export function checkCustomerAppUrl(
  raw: string,
  { production, staffOrigin }: { production: boolean; staffOrigin?: string },
): string {
  let url: URL;
  try {
    url = new URL(raw);
  } catch {
    throw new Error("VITE_CUSTOMER_APP_URL must be an absolute URL");
  }
  // http only in dev, or for a loopback host (the local kind cluster serves
  // production builds on http://localhost).
  const loopback = ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
  if (url.protocol !== "https:" && !(url.protocol === "http:" && (!production || loopback))) {
    throw new Error("VITE_CUSTOMER_APP_URL must use https");
  }
  if (staffOrigin !== undefined && url.origin === staffOrigin) {
    // Would make /login redirect to itself forever.
    throw new Error("VITE_CUSTOMER_APP_URL must be the customer app, not the staff app");
  }
  return url.origin;
}

// External destinations (TBC: McKesson to supply). https:/mailto: only; unset
// links still render, pointing to "#".
function optionalUrl(key: string): string | undefined {
  const value = getEnv(key, "").trim();
  return /^(https:\/\/|mailto:)/i.test(value) ? value : undefined;
}

export const STAFF_LINKS = {
  // The shared sign-in page: VITE_SIGNIN_URL when set, else the customer app's
  // /login. Either way it must pass the same checks (https, not this app).
  get signIn() {
    if (SIGN_IN_URL) {
      checkCustomerAppUrl(SIGN_IN_URL, urlCheckContext());
      return SIGN_IN_URL;
    }
    return `${customerAppUrl()}/login`;
  },
  get signedOut() {
    return `${customerAppUrl()}/login/signed-out`;
  },
  // "Contact IT Support": McKesson's contact page by default.
  get itSupport() {
    return optionalUrl("VITE_IT_SUPPORT_URL") ?? "https://www.mckesson.com/contact-us/";
  },
  get requestRole() {
    return optionalUrl("VITE_REQUEST_ROLE_URL");
  },
};
