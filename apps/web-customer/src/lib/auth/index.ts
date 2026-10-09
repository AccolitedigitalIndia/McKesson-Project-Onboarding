import { WEB_ENV } from "@lasso/api-types";
import { mockAuthProvider } from "./mock";
import { oktaAuthProvider } from "./okta";
import type { AuthProvider } from "./provider";

export const authProvider: AuthProvider =
  WEB_ENV.authProvider === "okta" ? oktaAuthProvider : mockAuthProvider;

// Called from App.tsx to block router mount until the active provider has
// resolved any persisted session. Mock mode's session state is a synchronous
// localStorage read, so it resolves immediately; Okta's resolve requires an
// async read from its token manager.
export async function authInit(): Promise<void> {
  if (WEB_ENV.authProvider === "okta") {
    await oktaAuthProvider.init();
  }
}

export type { AuthProvider };
