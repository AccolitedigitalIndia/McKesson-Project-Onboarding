import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

// Typed access to test-data/*.json. Add a new data file by adding a type and
// a loader here; specs and playwright.config.ts import from this module and
// never hardcode credentials, tokens or codes.

interface TestUser {
  email: string;
  name?: string;
}

export interface AuthData {
  signin: {
    password: string;
    code: string;
    wrongPassword: string;
    wrongCode: string;
  };
  customer: {
    linked: TestUser;
    unlinked: TestUser;
    unknown: TestUser;
    pendingInvite: TestUser & { newPassword: string };
  };
  staff: {
    emailDomain: string;
    admin: TestUser;
    specialist: TestUser;
    pendingRole: TestUser;
    noAccess: TestUser;
    unknown: TestUser;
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

export interface InvitationData {
  customerTenantCode: string;
  internalTenantCode: string;
  unknownTenantCode: string;
  inviteEmailPrefix: string;
  inviteEmailDomain: string;
  invalidEmail: string;
}

function loadInvitations(): InvitationData {
  const data = loadJson<InvitationData>("invitations.json");
  data.customerTenantCode = process.env.E2E_INVITE_TENANT_CODE ?? data.customerTenantCode;
  return data;
}

export const invitationData: InvitationData = loadInvitations();

// A new, never-invited address for one test run.
export function newInviteEmail(): string {
  const { inviteEmailPrefix, inviteEmailDomain } = invitationData;
  return `${inviteEmailPrefix}+${Date.now()}${Math.floor(Math.random() * 1000)}@${inviteEmailDomain}`;
}

// Servers the specs talk to. One place, so the config and specs agree.
export const urls = {
  web: process.env.E2E_BASE_URL ?? "http://localhost:5173",
  api: process.env.E2E_API_URL ?? "http://127.0.0.1:8000",
  staffWeb: process.env.E2E_STAFF_BASE_URL ?? "http://localhost:5174",
  staffApi: process.env.E2E_STAFF_API_URL ?? "http://127.0.0.1:8001",
  invitation: process.env.E2E_INVITATION_URL ?? "http://127.0.0.1:8007",
};

// The invitation service needs the user-service, PostgreSQL and Okta (secrets
// from Azure Key Vault), so its specs are opt-in: start it yourself and set
// E2E_INVITATION=true (and E2E_INVITATION_API_KEY if it requires a key).
// E2E_INVITATION_SEND=true additionally allows the specs that create real
// invitations in Okta (to .invalid addresses).
export const invitationEnabled = process.env.E2E_INVITATION === "true";
export const invitationSendEnabled = invitationEnabled && process.env.E2E_INVITATION_SEND === "true";
export const invitationApiKey = process.env.E2E_INVITATION_API_KEY ?? "";

// Staff landing-page specs need the staff app (web-internal + bff-internal),
// which Playwright starts only when E2E_STAFF=true; otherwise they skip. No
// database is needed: the landing page comes from the mock sign-in's groups.
export const staffEnabled = process.env.E2E_STAFF === "true";
