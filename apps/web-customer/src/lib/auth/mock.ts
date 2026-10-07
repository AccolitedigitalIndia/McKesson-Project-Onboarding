import { WEB_ENV } from "@lasso/api-types";
import { queryClient } from "../queryClient";
import type { AuthProvider } from "./provider";

const STORAGE_KEY = "lasso_jwt";

export const mockAuthProvider: AuthProvider = {
  async getToken() {
    return localStorage.getItem(STORAGE_KEY);
  },
  isAuthenticated() {
    return localStorage.getItem(STORAGE_KEY) !== null;
  },
  signOut() {
    queryClient.clear();
    localStorage.removeItem(STORAGE_KEY);
  },
  async signIn(email) {
    const response = await fetch(`${WEB_ENV.apiBaseUrl}/auth/mock-token`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email }),
    });
    if (!response.ok) {
      throw new Error(`Mock auth failed: ${response.status}`);
    }
    const data = (await response.json()) as { token: string };
    localStorage.setItem(STORAGE_KEY, data.token);
    return { kind: "complete" };
  },
};
