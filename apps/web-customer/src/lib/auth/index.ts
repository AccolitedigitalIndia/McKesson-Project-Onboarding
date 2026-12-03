import { WEB_ENV } from "@onboard/api-types";
import { mockAuthProvider } from "./mock";
import { bffAuthProvider } from "./bff";
import type { AuthProvider } from "./provider";

// "bff" (or "okta") means server-side login through bff-customer (HttpOnly session cookie).
export const authProvider: AuthProvider =
  WEB_ENV.authProvider === "bff" ? bffAuthProvider : mockAuthProvider;

// Called from App.tsx to block router mount until the active provider has
// resolved any persisted session. Mock mode reads localStorage synchronously;
// the BFF provider asks /auth/me whether the session cookie is valid.
export async function authInit(): Promise<void> {
  if (WEB_ENV.authProvider === "bff") {
    await bffAuthProvider.init();
  }
}

export type { AuthProvider };
