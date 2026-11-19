// Staff and customers share one sign-in page, hosted by web-customer. This is
// where web-internal sends anyone who is not signed in.
interface SignInEnv {
  VITE_SIGNIN_URL?: string;
  DEV: boolean;
}

const DEV_SIGN_IN_URL = "http://localhost:5173/login";

// Returns null when it is not configured outside dev, so the page can say so
// instead of sending people to a localhost address.
export function resolveSignInUrl(env: SignInEnv): string | null {
  const configured = env.VITE_SIGNIN_URL?.trim();
  if (configured) return configured;
  return env.DEV ? DEV_SIGN_IN_URL : null;
}

export const SIGN_IN_URL = resolveSignInUrl(import.meta.env);
