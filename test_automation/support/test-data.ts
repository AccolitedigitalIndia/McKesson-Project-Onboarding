import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

// Typed access to test-data/*.json. Add a new data file by adding a type and
// a loader here; specs and playwright.config.ts import from this module and
// never hardcode credentials, tokens or codes.

export interface AuthData {
  signin: {
    password: string;
    code: string;
    wrongPassword: string;
    wrongCode: string;
  };
  users: {
    heroCustomer: { email: string; name: string };
    unknown: { email: string };
    pendingInvite: { email: string; newPassword: string };
  };
  invites: {
    pending: string;
    expired: string;
    existingAccount: string;
  };
}

function loadJson<T>(file: string): T {
  const url = new URL(`../test-data/${file}`, import.meta.url);
  return JSON.parse(readFileSync(fileURLToPath(url), "utf8")) as T;
}

function loadAuth(): AuthData {
  const data = loadJson<AuthData>("auth.json");
  // Environment overrides, for pointing the suite at another environment.
  data.signin.password = process.env.E2E_SIGNIN_PASSWORD ?? data.signin.password;
  data.signin.code = process.env.E2E_SIGNIN_CODE ?? data.signin.code;
  return data;
}

export const authData: AuthData = loadAuth();
