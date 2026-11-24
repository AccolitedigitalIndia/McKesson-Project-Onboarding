export type SignInResult =
  | { kind: "complete" }
  // The browser is leaving for the IdP (OAuth redirect); nothing to do after.
  | { kind: "redirect" };

export interface AuthUser {
  name?: string;
  email?: string;
}

export interface AuthProvider {
  getToken(): Promise<string | null>;
  // Display identity of the signed-in user (null when signed out).
  getUser(): Promise<AuthUser | null>;
  isAuthenticated(): boolean;
  // `redirectTo` overrides where the browser lands afterwards (e.g. the
  // "You've been signed out" screen after an idle timeout).
  signOut(redirectTo?: string): void;
  // email is only used by the mock provider; redirect-based IdPs ignore it.
  signIn(email?: string): Promise<SignInResult>;
  // Redirect-based providers finish the login on /auth/callback.
  handleCallback?(): Promise<void>;
}
