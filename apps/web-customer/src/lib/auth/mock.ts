import { WEB_ENV } from "@onboard/api-types";
import { queryClient } from "../queryClient";
import type { AuthProvider } from "./provider";

const STORAGE_KEY = "onboard_jwt";

export const mockAuthProvider: AuthProvider = {
  async getToken() {
    return localStorage.getItem(STORAGE_KEY);
  },
  async getUser() {
    const token = localStorage.getItem(STORAGE_KEY);
    if (!token) return null;
    // Mock tokens are unsigned; read the display claims straight from the payload.
    try {
      const payload = token.split(".")[1] ?? "";
      const claims = JSON.parse(atob(payload.replace(/-/g, "+").replace(/_/g, "/"))) as {
        name?: string;
        email?: string;
      };
      return { name: claims.name, email: claims.email };
    } catch {
      return null;
    }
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
