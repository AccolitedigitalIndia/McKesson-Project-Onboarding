// Staff and customers share one sign-in page, hosted by web-customer. This is
// where web-internal sends anyone who is not signed in.
interface SignInEnv {
  VITE_SIGNIN_URL?: string;
  DEV?: boolean;
}

// The URL always comes from VITE_SIGNIN_URL (local dev: .env.development). Returns
// null when it is not set, so the page can say so instead of guessing an address.
export function resolveSignInUrl(env: SignInEnv): string | null {
  return env.VITE_SIGNIN_URL?.trim() || null;
}

export const SIGN_IN_URL = resolveSignInUrl(import.meta.env);
