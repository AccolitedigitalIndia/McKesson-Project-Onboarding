import type { AuthProvider, AuthUser } from "./provider";

export interface BffAuthConfig {
  // Backend routes (same origin: in dev the Vite proxy forwards them to the BFF).
  loginPath: string;
  logoutPath: string;
  mePath: string;
  // Where to land after sign-out.
  postLogoutPath?: string;
  // Runs on sign-out so the app can drop cached server state (e.g. React Query).
  onSignOut?: () => void;
  // Injection points for tests.
  fetchFn?: typeof fetch;
  navigate?: (url: string) => void;
}

export interface BffAuthProvider extends AuthProvider {
  // Asks the BFF whether a session cookie is valid. Await before mounting the
  // router so route guards see an accurate isAuthenticated().
  init(): Promise<void>;
  // Re-reads the session after the app's own sign-in screens set the cookie.
  refresh(): Promise<void>;
  // Always present (a no-op): the BFF finishes the login before the SPA loads.
  handleCallback(): Promise<void>;
}

interface MeResponse {
  sub?: string;
  email?: string;
  name?: string;
}

// The BFF owns the Okta code exchange and keeps the tokens server-side; the
// browser only holds an HttpOnly session cookie. There is no token to read here,
// so getToken() is always null and API calls rely on the cookie.
export function createBffAuthProvider(config: BffAuthConfig): BffAuthProvider {
  const doFetch = config.fetchFn ?? ((...args) => fetch(...args));
  const navigate = config.navigate ?? ((url: string) => window.location.assign(url));
  let user: AuthUser | null = null;
  let initPromise: Promise<void> | null = null;

  async function loadSession(): Promise<void> {
    try {
      const res = await doFetch(config.mePath, { credentials: "include" });
      if (!res.ok) {
        user = null;
        return;
      }
      const me = (await res.json()) as MeResponse;
      user = { name: me.name, email: me.email };
    } catch {
      user = null;
    }
  }

  return {
    init() {
      initPromise ??= loadSession();
      return initPromise;
    },
    refresh() {
      initPromise = loadSession();
      return initPromise;
    },
    async getToken() {
      return null;
    },
    async getUser() {
      return user;
    },
    isAuthenticated() {
      return user !== null;
    },
    signOut(redirectTo?: string) {
      config.onSignOut?.();
      user = null;
      void doFetch(config.logoutPath, { method: "POST", credentials: "include" })
        .catch(() => undefined)
        .finally(() => navigate(redirectTo ?? config.postLogoutPath ?? "/login"));
    },
    async signIn() {
      navigate(config.loginPath);
      return { kind: "redirect" };
    },
    // The BFF handles /auth/callback itself and redirects to the app root.
    async handleCallback() {},
  };
}
