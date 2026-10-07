export type SignInResult =
  | { kind: "complete" }
  | { kind: "awaiting-otp"; verify: (token: string) => Promise<void> };

export interface AuthProvider {
  getToken(): Promise<string | null>;
  isAuthenticated(): boolean;
  signOut(): void;
  signIn(email: string): Promise<SignInResult>;
}
