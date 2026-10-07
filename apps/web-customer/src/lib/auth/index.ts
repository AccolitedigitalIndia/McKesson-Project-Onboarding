import { WEB_ENV } from "@lasso/api-types";
import { mockAuthProvider } from "./mock";
import { supabaseAuthProvider, waitForInit as waitForSupabaseInit } from "./supabase";
import type { AuthProvider } from "./provider";

export const authProvider: AuthProvider =
  WEB_ENV.authProvider === "supabase" ? supabaseAuthProvider : mockAuthProvider;

// Called from App.tsx to block router mount until the active provider has
// resolved any persisted session. Mock mode's session state is a synchronous
// localStorage read, so it resolves immediately; Supabase's resolve requires
// an async call into its client.
export async function authInit(): Promise<void> {
  if (WEB_ENV.authProvider === "supabase") {
    await waitForSupabaseInit();
  }
}

export type { AuthProvider };
