import "./env.ts";

// The one place that reads process.env. Everything the suite can be told from outside (the shell,
// CI, or test_automation/.env) is listed here, with its default, so a new setting is added once and
// found once. Specs and support modules import `config`; none of them read process.env themselves.
// (tc-report.ts is the exception: it runs on its own, outside Playwright, and reads RESULTS_JSON.)
//
// This file holds settings only. Test data (customers, tenants, codes) is in test-data/*.json and
// is loaded by support/test-data.ts; which target the run uses (the profiles of
// test-data/environments.json) is also decided there, from config.env. Secrets are read here and
// never printed. See .env.example for what each variable does, and CONVENTIONS.md.

const read = (name: string): string | undefined => process.env[name];
const text = (name: string, fallback = ""): string => read(name) ?? fallback;
/** "true" switches a setting on; anything else, or nothing, leaves it off. */
const flag = (name: string): boolean => read(name) === "true";
const number = (name: string, fallback: number): number => Number(read(name) ?? fallback);
const list = (name: string): string[] =>
  text(name)
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);

const oktaUserLimit = number("OKTA_USER_LIMIT", 10);

export const config = {
  /** Which profile of test-data/environments.json the run targets: local, testing, ... */
  env: text("E2E_ENV", "local"),
  ci: !!read("CI"),

  /** Servers already running on the suite's ports stop the run with an error unless this is "true". */
  reuseServers: flag("E2E_REUSE_SERVERS"),
  /** How to call poetry for the Python servers, e.g. "python -m poetry". */
  poetry: text("E2E_POETRY", "poetry"),
  /** Where the repository root is, seen from test_automation. */
  repoRoot: text("E2E_REPO_ROOT", "../"),
  /** Moves the customer web app to another local port (the API stays on 8000). */
  webPort: read("E2E_WEB_PORT"),

  /** Addresses that win over the profile of the target. Unset means "use the profile". */
  urls: {
    web: read("E2E_BASE_URL"),
    api: read("E2E_API_URL"),
    staffWeb: read("E2E_STAFF_BASE_URL"),
    staffApi: read("E2E_STAFF_API_URL"),
    invitation: read("E2E_INVITATION_URL"),
  },

  /** Switches that turn groups of specs on or off. */
  features: {
    signinV2: flag("E2E_SIGNIN_V2"),
    invitation: flag("E2E_INVITATION"),
    invitationSend: flag("E2E_INVITATION_SEND"),
    invitationV2: flag("E2E_INVITATION_V2"),
    passkey: flag("E2E_PASSKEY"),
    slow: flag("E2E_SLOW"),
    db: flag("E2E_DB"),
    staffRoles: flag("E2E_STAFF_ROLES"),
  },

  /** Defects (Jira keys) the target has fixed: their tests must now pass. "ALL" means every one. */
  fixedDefects: list("E2E_FIXED").map((s) => s.toUpperCase()),

  signin: {
    password: read("E2E_SIGNIN_PASSWORD"),
    code: read("E2E_SIGNIN_CODE"),
  },
  tenants: {
    invite: read("E2E_INVITE_TENANT_CODE"),
    activation: read("E2E_ACTIVATION_TENANT_CODE"),
  },
  session: {
    idleSeconds: number("E2E_SESSION_IDLE_SECONDS", 300),
    warningSeconds: number("E2E_SESSION_WARNING_SECONDS", 60),
  },
  /** A saved customer whose passkey the passkey specs reuse (test-output/passkey-customers). */
  passkeyCustomer: read("E2E_PASSKEY_CUSTOMER"),

  database: {
    /** E2E_DATABASE_URL, else DATABASE_URL; test-data.ts then falls back to the BFF's .env.local. */
    url: read("E2E_DATABASE_URL") ?? read("DATABASE_URL"),
  },

  invitationApiKey: text("E2E_INVITATION_API_KEY"),

  okta: {
    orgUrl: text("OKTA_ORG_URL", "https://integrator-9693938.okta.com").replace(/\/+$/, ""),
    adminToken: text("OKTA_ADMIN_API_TOKEN"),
    userLimit: oktaUserLimit,
    /** The clean-up starts when this many users exist (default: two below the limit). */
    cleanupAt: number("OKTA_CLEANUP_AT", oktaUserLimit - 2),
    cleanupOff: read("OKTA_CLEANUP") === "off",
    customerGroup: text("E2E_OKTA_CUSTOMER_GROUP", "customer"),
    serviceAppLabel: text("E2E_OKTA_SERVICE_APP_LABEL", "OAuth - Ext"),
    serviceAppUsesDpop: text("E2E_OKTA_SERVICE_DPOP", "true") === "true",
    hookSecret: read("E2E_OKTA_HOOK_SECRET"),
  },

  /**
   * The test mailbox (support/mailbox.ts). Test users are plus-aliases of `base`
   * (name+e2e-<tag>@bounteous.com: the QA Okta org accepts only @bounteous.com), so their
   * emails land in that Outlook mailbox, which the suite reads through Microsoft Graph.
   */
  mail: {
    /** The real address the aliases are made from, e.g. first.last@bounteous.com. */
    base: text("E2E_MAIL_BASE").trim().toLowerCase(),
    /** An Entra app registration (public client, delegated Mail.Read). */
    graphClientId: text("MS_GRAPH_CLIENT_ID"),
    graphTenant: text("MS_GRAPH_TENANT_ID", "organizations"),
    /** Where `npm run mail:login` keeps the refresh token (git-ignored), relative to test_automation. */
    graphTokenFile: text("MS_GRAPH_TOKEN_FILE", ".auth/ms-graph-token.json"),
    /** Read only this mail folder (e.g. an Outlook rule moves +e2e- mail there). Unset: all mail. */
    folder: text("E2E_MAIL_FOLDER"),
  },

  /**
   * TEMPORARY sign-in bypass (support/auth/password.ts): staff sign in with an email and password at
   * <staff app>/login/ba (ADR-0009, local/dev/QA only) instead of Okta. One user per role; the users
   * already exist and have their password (PWLOGIN_0004 or set once by hand). Remove with the module.
   */
  passwordLogin: {
    enabled: flag("E2E_PASSWORD_LOGIN"),
    password: text("E2E_PW_STAFF_PASSWORD"),
    /** Own password of the Sales user, when it is not the shared one above. */
    salesPassword: text("E2E_PW_STAFF_SALES_PASSWORD"),
    staff: {
      specialist: text("E2E_PW_STAFF_SPECIALIST"),
      teamlead: text("E2E_PW_STAFF_TEAMLEAD"),
      admin: text("E2E_PW_STAFF_ADMIN"),
      /** Sales (bd.sales_ae): releases the case after the lookups (MPL-1061 review task). */
      sales: text("E2E_PW_STAFF_SALES"),
    },
  },

  staff: {
    api: text("E2E_STAFF_API_URL", "http://127.0.0.1:8011"),
    webOrigin: text("E2E_STAFF_WEB_ORIGIN", "http://localhost:5184"),
    userServiceUrl: text("E2E_USER_SERVICE_URL", "http://127.0.0.1:8013"),
    userServiceKeyBffInternal: text("E2E_USER_SERVICE_TOKEN_BFF_INTERNAL"),
    userServiceKeyInvitation: text("E2E_USER_SERVICE_TOKEN_INVITATION"),
  },
} as const;
