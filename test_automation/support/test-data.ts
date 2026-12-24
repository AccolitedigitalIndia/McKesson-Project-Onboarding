import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { config } from "./config";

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
    apiDemo: TestUser & { customerId: string };
    linked: TestUser & { customerId: string };
    unlinked: TestUser;
    unknown: TestUser;
    pendingInvite: TestUser & { newPassword: string; customerId: string };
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
  data.signin.password = config.signin.password ?? data.signin.password;
  data.signin.code = config.signin.code ?? data.signin.code;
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
  activationTenantCode: string;
  activationEmailPrefix: string;
}

function loadInvitations(): InvitationData {
  const data = loadJson<InvitationData>("invitations.json");
  data.customerTenantCode = config.tenants.invite ?? data.customerTenantCode;
  data.activationTenantCode = config.tenants.activation ?? data.activationTenantCode;
  return data;
}

export const invitationData: InvitationData = loadInvitations();

// A new, never-invited address for one test run. Use it where nothing is sent
// (the request is refused, or answers before Okta is called). Locally it is on
// .invalid, which never resolves; a deployed service refuses .invalid as an
// email address, so there it is on the profile's inviteEmailDomain. For a test
// that really sends an invitation, use a test alias (newInbox, support/mailbox.ts).
export function newInviteEmail(): string {
  const { inviteEmailPrefix } = invitationData;
  const domain = environment.inviteEmailDomain ?? invitationData.inviteEmailDomain;
  return `${inviteEmailPrefix}+${Date.now()}${Math.floor(Math.random() * 1000)}@${domain}`;
}

// The target environment (test-data/environments.json), chosen with E2E_ENV.
// 'local' (the default): Playwright starts the apps with the local mock
// sign-in (customers and staff). Other targets are already running somewhere;
// specs that need a test-only helper the target lacks skip with the reason.
interface EnvironmentProfile {
  web: string;
  api: string;
  staffWeb?: string;
  staffApi?: string;
  invitation?: string;
  // Customer tenant the invitation specs invite to, and the domain of
  // never-sent addresses (see newInviteEmail), when they differ from
  // test-data/invitations.json.
  inviteTenantCode?: string;
  inviteEmailDomain?: string;
  startServers: boolean;
  ignoreHttpsErrors: boolean;
  features: {
    customerSignin: boolean;
    mockSignin: boolean;
    mockAuth: boolean;
    staffHandOff: boolean;
    staffSignin: boolean;
  };
}

const profiles = loadJson<Record<string, EnvironmentProfile | string>>("environments.json");

function profile(name: string): EnvironmentProfile {
  const found = profiles[name];
  if (!found || typeof found === "string" || name.startsWith("_")) {
    const known = Object.keys(profiles).filter((k) => !k.startsWith("_"));
    throw new Error(`Unknown E2E_ENV '${name}'. Known: ${known.join(", ")}`);
  }
  return found;
}

const envName = config.env;
export const environment = { name: envName, ...profile(envName) };
const local = profile("local");

// Servers the specs talk to. One place, so the config and specs agree. An
// E2E_*_URL variable wins over the profile.
// Local run only: E2E_WEB_PORT moves the customer web app to another port, e.g. when your own
// dev server holds 5173. The API stays on 8000: the web app's dev proxy is fixed to it. The config, the specs and the API calls all read
// the URLs below, so one variable is enough.
function withPort(url: string, port: string | undefined): string {
  if (!port || !environment.startServers) return url;
  const u = new URL(url);
  u.port = port;
  return u.origin;
}

export const urls = {
  web: config.urls.web ?? withPort(environment.web, config.webPort),
  api: config.urls.api ?? environment.api,
  staffWeb: config.urls.staffWeb ?? environment.staffWeb ?? local.staffWeb!,
  staffApi: config.urls.staffApi ?? environment.staffApi ?? local.staffApi!,
  invitation: config.urls.invitation ?? environment.invitation ?? local.invitation!,
};

// What the target offers (see 'features' in environments.json).
export const features = environment.features;
// E2E_SIGNIN_V2=true: the target's web app and BFF carry dev's 9 Dec sign-in fixes (a reserved-domain
// email gets "Enter a valid email address." on the page, MPL-1002; every sign-in asks Okta to
// authenticate again with max_age 0, MPL-992). Until then those two specs are expected to fail.
export const signinV2 = config.features.signinV2;
export const SKIP_NO_CUSTOMER_SIGNIN = `needs an identity provider behind the customer sign-in, which E2E_ENV=${environment.name} does not have`;
export const SKIP_NO_MOCK_SIGNIN = `needs the local mock sign-in (SIGNIN_GATEWAY=mock, ENVIRONMENT=local only), which E2E_ENV=${environment.name} does not have`;
export const SKIP_NO_MOCK_AUTH =
  "needs /auth/mock-token, which the apps no longer have (MPL-351); to be rewritten for real Okta users";
export const SKIP_NO_STAFF_HANDOFF = `staff hand-off is not configured on E2E_ENV=${environment.name}`;

// The invitation service needs the user-service, PostgreSQL and Okta (secrets
// from Azure Key Vault), so its specs are opt-in: start it yourself and set
// E2E_INVITATION=true (and E2E_INVITATION_API_KEY if it requires a key).
// E2E_INVITATION_SEND=true additionally allows the specs that create real
// invitations in Okta (to .invalid addresses).
export const invitationApiKey = config.invitationApiKey;
// On a deployed target the service is always running, so a configured API key
// is enough to switch the specs on.
export const invitationEnabled =
  config.features.invitation ||
  (!environment.startServers && !!environment.invitation && !!invitationApiKey);
export const invitationSendEnabled =
  invitationEnabled && config.features.invitationSend;
// E2E_INVITATION_V2=true: the target runs dev's MPL-971 / MPL344-D2 invitation service (202
// "accepted", names limited to 50 letters, reset-factors, recovery-state by Okta id). Set it
// once QA is redeployed with that code; without it those specs are skipped.
export const invitationV2 = invitationEnabled && config.features.invitationV2;
export const SKIP_NO_INVITATION_V2 =
  "needs the invitation service with dev's MPL-971 / MPL344-D2 change: set E2E_INVITATION_V2=true once QA runs it";
export const SKIP_NO_INVITATION_SEND =
  "creates real users in Okta: set E2E_INVITATION_SEND=true (and E2E_INVITATION_API_KEY on a deployed target)";

// The profile's tenant wins over invitations.json; E2E_INVITE_TENANT_CODE wins over both.
if (!config.tenants.invite && environment.inviteTenantCode) {
  invitationData.customerTenantCode = environment.inviteTenantCode;
}

// Slow specs (real-time waits of several minutes, e.g. the session timeout) are
// opt-in: E2E_SLOW=true. Locally the API gets the session limits below
// (playwright.config.ts); a deployed target uses its own (QA: 300 s idle).
// Passkeys are out of scope for the Phase 1 release: every test about passkey
// functionality (creating one at setup, signing in with one, a refused one) is skipped
// unless E2E_PASSKEY=true. The setup and sign-in flows themselves still run: where a
// passkey step is still shown, the tests continue without a passkey.
export const passkeysInScope = config.features.passkey;
export const SKIP_PASSKEY_OUT_OF_SCOPE =
  "passkey is out of scope for the Phase 1 release: set E2E_PASSKEY=true to run it";

export const slowEnabled = config.features.slow;
export const SKIP_NO_SLOW = "slow (waits several minutes in real time): set E2E_SLOW=true";
export const sessionIdleSeconds = config.session.idleSeconds;
export const sessionWarningSeconds = config.session.warningSeconds;

// Staff landing-page specs need a staff sign-in: locally the staff mock sign-in
// (bff-internal with SIGNIN_GATEWAY=mock, started by playwright.config.ts). No
// deployed environment has the staff app or a staff Okta app yet.
export const SKIP_NO_STAFF_SIGNIN = `needs a staff sign-in (the staff app), which E2E_ENV=${environment.name} does not have`;

// The workflow runner flows (Workflow Test Console, then the staff queues) need a deployed staff app
// with the runner and Temporal behind it (QA or dev). Locally that is the start-wfc skill, which the
// suite does not start, so the local target skips them.
export const workflowRunnerAvailable = environment.name !== "local";
export const SKIP_NO_WORKFLOW_RUNNER = `needs the staff app with the workflow runner and Temporal (QA or dev), which E2E_ENV=${environment.name} does not start`;

// The organisation NPI a console start carries. Since dev #182 the console's Start tab picks one of ten
// real, active organisations of the public NPI registry (web-internal `lib/registryNpis.ts`), so the live
// NPI lookup FINDS it; before, it was always 1234567893, which the registry does not know. A test that
// depends on either answer sets the NPI itself (`wfConsole.fireStart(name, { npi })`) so it behaves the
// same on every build.
/** A valid NPI (check digit right) that the public registry does not know: the lookup answers "not found". */
export const NPI_NOT_IN_REGISTRY = "1234567893";
/** An organisation NPI the public registry knows (the first of dev's `REGISTRY_NPIS`): the lookup finds it. */
export const NPI_IN_REGISTRY = "1558531244";

// Database mode, opt-in with E2E_DB=true. Without it the BFFs run on their
// in-memory fixtures (no database). With it both BFFs get DATABASE_URL, the
// customer API enforces customer links (customer_users / onboard.user), and
// support/global-setup.ts seeds the customers and links the test customers.
//
// The URL comes from E2E_DATABASE_URL, else DATABASE_URL, else
// apps/mckesson-onboard-bff-customer/.env.local (the file the repo's db scripts read). It is never
// logged or written anywhere. Local only: a deployed target has its own
// database, which this suite never writes to.
export const dbEnabled = config.features.db && environment.startServers;

function dotenvValue(file: string, key: string): string | undefined {
  let text: string;
  try {
    text = readFileSync(fileURLToPath(new URL(file, import.meta.url)), "utf8");
  } catch {
    return undefined;
  }
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line.startsWith(`${key}=`)) continue;
    const value = line
      .slice(key.length + 1)
      .trim()
      .replace(/^(["'])(.*)\1$/, "$2");
    return value || undefined;
  }
  return undefined;
}

export function databaseUrl(): string {
  const url =
    config.database.url ??
    dotenvValue("../../apps/mckesson-onboard-bff-customer/.env.local", "DATABASE_URL");
  if (!url) {
    throw new Error(
      "E2E_DB=true needs a database: set E2E_DATABASE_URL or DATABASE_URL, or DATABASE_URL in apps/mckesson-onboard-bff-customer/.env.local",
    );
  }
  return url;
}
