// Author: Mehzabeen Malik
//
// Which pages open without signing in, and which of those run session
// monitoring (the 1.9a expiry warning and keep-alive) for a signed-in visitor.

// Sign-in, activation and password recovery: no customer session exists yet
// (or one is being set up), so there is nothing to monitor. Also /auth/callback.
export function isSignInFlowPath(path: string): boolean {
  return (
    path === "/login" ||
    path.startsWith("/login/") ||
    path === "/activate" ||
    path.startsWith("/activate/") ||
    path === "/forgot-password" ||
    path.startsWith("/forgot-password/") ||
    path === "/reset-password" ||
    path.startsWith("/reset-password/") ||
    path === "/auth/callback"
  );
}

// Pages anyone can read, signed in or not: the legal pages, and in development
// the design system gallery and its page examples (production builds do not
// have them). A signed-in visitor keeps session monitoring here.
export function isOpenContentPath(path: string): boolean {
  return (
    path.startsWith("/legal/") ||
    path === "/playground" ||
    (import.meta.env.DEV &&
      ["/dev/design-system", "/dev/legal-page", "/dev/status-page"].includes(path))
  );
}

// Reachable while signed out.
export function isPublicPath(path: string): boolean {
  return isSignInFlowPath(path) || isOpenContentPath(path);
}

// Session monitoring runs for a signed-in user everywhere except the sign-in flows.
export function monitorsSession(path: string): boolean {
  return !isSignInFlowPath(path);
}
