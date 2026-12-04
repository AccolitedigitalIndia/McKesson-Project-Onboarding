<<<<<<< HEAD
import { WEB_ENV } from "@onboard/api-types";
import { mockAuthProvider } from "./mock";
=======
>>>>>>> adf727bbaafb830eac6f29fc9c27d7d2c124eb6b
import { bffAuthProvider } from "./bff";
import type { AuthProvider } from "./provider";

// Server-side login through bff-customer: the browser holds only an HttpOnly
// session cookie (there is no token in the browser).
export const authProvider: AuthProvider = bffAuthProvider;

// Called from App.tsx to block router mount until /auth/me has said whether
// the session cookie is valid.
export async function authInit(): Promise<void> {
  await bffAuthProvider.init();
}

export type { AuthProvider };
