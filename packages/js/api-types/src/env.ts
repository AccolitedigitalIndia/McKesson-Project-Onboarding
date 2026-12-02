export function getEnv(key: string, fallback?: string): string {
  // Access import.meta.env directly (no aliasing) so Vite's static
  // substitution finds it and inlines the env object at build time.
  // Aliasing via `const m = import.meta; m.env.X` leaves Vite blind and
  // every call falls through to its fallback at runtime.
  const env = (import.meta as unknown as { env?: Record<string, string> }).env;
  const value = env?.[key];
  if (value !== undefined && value !== "") return value;
  if (fallback !== undefined) return fallback;
  throw new Error(`Missing required environment variable: ${key}`);
}

export const WEB_ENV = {
  get apiBaseUrl() {
    return getEnv("VITE_API_BASE_URL", "http://localhost:8000");
  },
  // "mock": dev-only Bearer JWT from /auth/mock-token (no sign-in screens).
  // "bff" (alias "okta"): server-side session cookie set by the BFF, through
  // the app's own sign-in screens; the BFF picks the identity gateway.
  get authProvider(): "mock" | "bff" {
    const value = getEnv("VITE_AUTH_PROVIDER", "mock");
    return value === "okta" || value === "bff" ? "bff" : "mock";
  },
  // Customer sign-in transport: "gateway" (BFF sign-in routes) or "okta_js"
  // (okta-auth-js in the browser). Anything else falls back to "gateway".
  get signinTransport(): "gateway" | "okta_js" {
    return getEnv("VITE_SIGNIN_TRANSPORT", "gateway") === "okta_js" ? "okta_js" : "gateway";
  },
  // Public Okta values for the okta_js transport (never a secret).
  get oktaIssuer() {
    return getEnv("VITE_OKTA_ISSUER", "");
  },
  get oktaClientId() {
    return getEnv("VITE_OKTA_CLIENT_ID", "");
  },
};
