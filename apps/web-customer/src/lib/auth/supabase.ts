import { createClient, type Session, type SupabaseClient } from "@supabase/supabase-js";
import { WEB_ENV } from "@lasso/api-types";
import { queryClient } from "../queryClient";
import type { AuthProvider } from "./provider";

// Supabase client is created lazily so mock-mode builds don't construct it
// (they'd fail on empty VITE_SUPABASE_URL). First call to any method —
// typically the auth-init gate on App mount — triggers construction,
// installs the onAuthStateChange listener, and kicks off the stored-session
// hydration promise.
let _client: SupabaseClient | null = null;
let cachedSession: Session | null = null;
let initPromise: Promise<void> | null = null;

function getClient(): SupabaseClient {
  if (_client) return _client;
  if (!WEB_ENV.supabaseUrl || !WEB_ENV.supabasePublishableKey) {
    throw new Error(
      "Supabase is not configured: set VITE_SUPABASE_URL and VITE_SUPABASE_PUBLISHABLE_KEY",
    );
  }
  // PKCE flow binds the OTP exchange to the originating browser via a
  // verifier stashed in localStorage on signInWithOtp. Scanner-prefetch
  // protection is separate — comes from the email template sending only
  // the code with no magic-link URL (see runbook step 6 and the
  // `emailRedirectTo` omission below). PKCE is defense-in-depth in case
  // URL-based flows are ever re-introduced.
  _client = createClient(WEB_ENV.supabaseUrl, WEB_ENV.supabasePublishableKey, {
    auth: { flowType: "pkce" },
  });
  _client.auth.onAuthStateChange((_event, session) => {
    cachedSession = session;
  });
  return _client;
}

// Resolves once the initial session (if any) has been loaded from storage
// and assigned to cachedSession. App.tsx awaits this before mounting the
// router so beforeLoad guards see an accurate isAuthenticated() result
// on cold page load.
export function waitForInit(): Promise<void> {
  if (initPromise) return initPromise;
  initPromise = getClient()
    .auth.getSession()
    .then(({ data }) => {
      cachedSession = data.session;
    });
  return initPromise;
}

export const supabaseAuthProvider: AuthProvider = {
  async getToken() {
    if (!cachedSession) return null;
    // expires_at is unix seconds. Refresh if we're within 120s of expiry —
    // Supabase's auto-refresh handles this on a timer, but backgrounded tabs,
    // post-sleep wake-ups, and laptop clock drift on conference WiFi (NTP
    // often blocked) can all leave the cached session stale. A wider cushion
    // is cheap belt-and-suspenders against those.
    const now = Math.floor(Date.now() / 1000);
    const expiresAt = cachedSession.expires_at ?? 0;
    if (expiresAt - now < 120) {
      const { data, error } = await getClient().auth.refreshSession();
      if (error || !data.session) {
        cachedSession = null;
        return null;
      }
      cachedSession = data.session;
    }
    return cachedSession.access_token;
  },
  isAuthenticated() {
    return cachedSession !== null;
  },
  signOut() {
    queryClient.clear();
    void getClient().auth.signOut();
  },
  async signIn(email) {
    const client = getClient();
    // shouldCreateUser is driven by VITE_ALLOW_SIGNUP (default false).
    // The Supabase project's "Allow new users to sign up" is the
    // authoritative server-side gate; this is the client-side complement.
    // Both must be true for self-register to work.
    //
    // emailRedirectTo is intentionally omitted — the email template
    // sends only the OTP code, no magic-link URL. No URL means scanners
    // have nothing to prefetch and consume before the user clicks.
    const { error } = await client.auth.signInWithOtp({
      email,
      options: { shouldCreateUser: WEB_ENV.allowSignup },
    });
    if (error) throw new Error(error.message);
    return {
      kind: "awaiting-otp",
      verify: async (token: string) => {
        const { error: verifyError } = await client.auth.verifyOtp({
          email,
          token,
          type: "email",
        });
        if (verifyError) throw new Error(verifyError.message);
      },
    };
  },
};
