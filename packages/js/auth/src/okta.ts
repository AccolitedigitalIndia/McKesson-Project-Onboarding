import { OktaAuth } from "@okta/okta-auth-js";
import type { AuthProvider } from "./provider";

export interface OktaConfig {
  issuer: string;
  clientId: string;
  redirectUri: string;
  postLogoutRedirectUri: string;
  // Runs on sign-out so the app can drop cached server state (e.g. React Query).
  onSignOut?: () => void;
}

export interface OktaAuthProvider extends AuthProvider {
  // Reads any token saved by a previous page load. Await before mounting the
  // router so route guards see an accurate isAuthenticated().
  init(): Promise<void>;
  handleCallback(): Promise<void>;
}

// The client is created lazily so apps running in mock mode (no Okta config)
// never construct it — OktaAuth throws on an empty issuer.
export function createOktaAuthProvider(config: OktaConfig): OktaAuthProvider {
  let client: OktaAuth | null = null;
  let authenticated = false;
  let initPromise: Promise<void> | null = null;
  let callbackPromise: Promise<void> | null = null;

  function getClient(): OktaAuth {
    if (client) return client;
    if (!config.issuer || !config.clientId) {
      throw new Error("Okta is not configured: issuer and clientId are required");
    }
    client = new OktaAuth({
      issuer: config.issuer,
      clientId: config.clientId,
      redirectUri: config.redirectUri,
      scopes: ["openid", "profile", "email"],
      // Authorization Code + PKCE. A browser app can't keep a client secret, so
      // PKCE (a one-time verifier proven at code exchange) protects the code.
      pkce: true,
      // sessionStorage: tokens die with the tab instead of lingering on disk.
      tokenManager: { storage: "sessionStorage", autoRenew: true },
    });
    return client;
  }

  return {
    init() {
      if (initPromise) return initPromise;
      initPromise = getClient()
        .tokenManager.get("accessToken")
        .then((token) => {
          authenticated = token !== undefined;
        })
        .catch(() => {
          authenticated = false;
        });
      return initPromise;
    },
    async getToken() {
      // tokenManager.get() renews an expired token before returning it.
      const token = await getClient().tokenManager.get("accessToken");
      if (!token || !("accessToken" in token)) return null;
      return token.accessToken;
    },
    async getUser() {
      // The ID token carries the profile claims requested by the "profile" and
      // "email" scopes; no extra network call needed.
      const token = await getClient().tokenManager.get("idToken");
      const claims = token && "claims" in token ? token.claims : undefined;
      if (!claims) return null;
      return { name: claims.name, email: claims.email };
    },
    isAuthenticated() {
      return authenticated;
    },
    signOut() {
      config.onSignOut?.();
      authenticated = false;
      void getClient().signOut({ postLogoutRedirectUri: config.postLogoutRedirectUri });
    },
    async signIn() {
      await getClient().signInWithRedirect({ originalUri: "/" });
      return { kind: "redirect" };
    },
    // The authorization code is single-use, and React StrictMode runs effects
    // twice in dev — share one promise so the exchange only happens once.
    handleCallback() {
      if (callbackPromise) return callbackPromise;
      callbackPromise = (async () => {
        const params = new URLSearchParams(window.location.search);

        // Okta redirects back with ?error=... (and no code) when it refuses the
        // sign-in, e.g. the user is not assigned to the app. Surface that
        // reason instead of letting the SDK fail on a missing PKCE verifier.
        const oauthError = params.get("error");
        if (oauthError) {
          throw new Error(params.get("error_description") ?? oauthError);
        }

        // No code means this URL was reached without a login in progress
        // (page refresh, back button). The code is single-use, so a replay
        // cannot work — if a session already exists just go home.
        if (!params.get("code")) {
          const token = await getClient().tokenManager.get("accessToken");
          if (token) {
            authenticated = true;
            window.location.replace("/");
            return;
          }
          throw new Error("No sign-in in progress. Return to the login page and try again.");
        }

        await getClient().handleLoginRedirect();
        authenticated = true;
      })();
      return callbackPromise;
    },
  };
}
