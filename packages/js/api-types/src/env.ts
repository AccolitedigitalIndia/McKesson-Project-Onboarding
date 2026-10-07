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
  get authProvider() {
    return getEnv("VITE_AUTH_PROVIDER", "mock");
  },
  get supabaseUrl() {
    return getEnv("VITE_SUPABASE_URL", "");
  },
  get supabasePublishableKey() {
    return getEnv("VITE_SUPABASE_PUBLISHABLE_KEY", "");
  },
  get allowSignup() {
    return getEnv("VITE_ALLOW_SIGNUP", "false") === "true";
  },
};
