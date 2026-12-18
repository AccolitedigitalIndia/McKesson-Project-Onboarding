// Microsoft Graph access to the test mailbox (support/mailbox.ts), as the mailbox's owner.
//
// The QA Okta org accepts only @bounteous.com invitees, so test users are plus-aliases of a real
// Bounteous address and their emails (activation links, sign-in and reset codes) land in that
// person's Outlook. The suite reads them with Graph's delegated Mail.Read permission.
//
// Needs an Entra app registration (a public client with delegated Mail.Read and "Allow public
// client flows" on) and two settings in test_automation/.env:
//   MS_GRAPH_CLIENT_ID   the app registration's Application (client) ID
//   MS_GRAPH_TENANT_ID   the Bounteous tenant ID (default "organizations")
// Then sign in once, as the mailbox's owner (from test_automation/):
//   npm run mail:login
// It shows a code to enter at https://microsoft.com/devicelogin and keeps the refresh token in
// MS_GRAPH_TOKEN_FILE (default .auth/ms-graph-token.json, git-ignored). Runs refresh it from there;
// when it expires or is revoked they say so, and you run mail:login again.
//
// Tokens are never printed or written anywhere else. Self-contained (node: imports only) so Node can
// run the login directly.
import { existsSync, mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { config } from "./config.ts";

const SCOPE = "offline_access https://graph.microsoft.com/Mail.Read";
const GRAPH = "https://graph.microsoft.com/v1.0";

const ROOT = fileURLToPath(new URL("..", import.meta.url));
export const graphTokenFile = resolve(ROOT, config.mail.graphTokenFile);

const authority = () =>
  `https://login.microsoftonline.com/${encodeURIComponent(config.mail.graphTenant)}/oauth2/v2.0`;

/** True when the suite can read the mailbox: an app registration and a saved sign-in. */
export function graphConfigured(): boolean {
  return !!config.mail.graphClientId && existsSync(graphTokenFile);
}

interface TokenAnswer {
  access_token?: string;
  refresh_token?: string;
  expires_in?: number;
  error?: string;
  interval?: number;
}

async function tokenCall(body: Record<string, string>): Promise<TokenAnswer> {
  const res = await fetch(`${authority()}/token`, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({ client_id: config.mail.graphClientId, ...body }),
  });
  return (await res.json()) as TokenAnswer;
}

function saveRefreshToken(token: string): void {
  mkdirSync(dirname(graphTokenFile), { recursive: true });
  const tmp = `${graphTokenFile}.${process.pid}.tmp`;
  writeFileSync(tmp, JSON.stringify({ refresh_token: token, saved: new Date().toISOString() }), {
    mode: 0o600,
  });
  renameSync(tmp, graphTokenFile);
}

let cached: { token: string; until: number } | null = null;

/** An access token for Graph, refreshed from the saved sign-in when needed. */
export async function graphAccessToken(): Promise<string> {
  if (cached && Date.now() < cached.until) return cached.token;
  if (!graphConfigured()) {
    throw new Error("the test mailbox is not set up: set MS_GRAPH_CLIENT_ID and run npm run mail:login");
  }
  const saved = JSON.parse(readFileSync(graphTokenFile, "utf8")) as { refresh_token: string };
  const answer = await tokenCall({
    grant_type: "refresh_token",
    refresh_token: saved.refresh_token,
    scope: SCOPE,
  });
  if (!answer.access_token) {
    throw new Error(
      `Microsoft refused the saved mailbox sign-in (${answer.error ?? "no reason given"}): run npm run mail:login again`,
    );
  }
  if (answer.refresh_token) saveRefreshToken(answer.refresh_token);
  cached = {
    token: answer.access_token,
    until: Date.now() + Math.max((answer.expires_in ?? 3600) - 120, 60) * 1000,
  };
  return cached.token;
}

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

/** GET a Graph path (/me/...) as JSON, waiting out throttling (429/503 with Retry-After). */
export async function graphGet<T>(path: string, headers: Record<string, string> = {}): Promise<T> {
  for (let attempt = 1; ; attempt++) {
    const res = await fetch(`${GRAPH}${path}`, {
      headers: { Authorization: `Bearer ${await graphAccessToken()}`, Accept: "application/json", ...headers },
    });
    if (res.ok) return (await res.json()) as T;
    if ((res.status === 429 || res.status === 503) && attempt < 4) {
      await sleep(Math.min(Number(res.headers.get("retry-after") ?? 5), 30) * 1000);
      continue;
    }
    if (res.status === 401 && attempt === 1) {
      cached = null; // expired early: refresh once
      continue;
    }
    let code = "";
    try {
      code = ((await res.json()) as { error?: { code?: string } }).error?.code ?? "";
    } catch {
      // no JSON body
    }
    throw new Error(`Microsoft Graph answered HTTP ${res.status}${code ? ` (${code})` : ""}`);
  }
}

/** Signs the mailbox's owner in once with a device code and keeps the refresh token. */
async function deviceLogin(): Promise<void> {
  if (!config.mail.graphClientId) {
    throw new Error("MS_GRAPH_CLIENT_ID is not set (test_automation/.env)");
  }
  const res = await fetch(`${authority()}/devicecode`, {
    method: "POST",
    headers: { "Content-Type": "application/x-www-form-urlencoded" },
    body: new URLSearchParams({ client_id: config.mail.graphClientId, scope: SCOPE }),
  });
  const start = (await res.json()) as {
    device_code?: string;
    message?: string;
    interval?: number;
    expires_in?: number;
    error?: string;
    error_description?: string;
  };
  if (!start.device_code) {
    throw new Error(`could not start the sign-in: ${start.error ?? res.status} ${start.error_description ?? ""}`);
  }
  // Microsoft's own instruction: the address to open and the one-time code to type there.
  console.log(start.message);
  let wait = (start.interval ?? 5) * 1000;
  const deadline = Date.now() + (start.expires_in ?? 900) * 1000;
  while (Date.now() < deadline) {
    await sleep(wait);
    const answer = await tokenCall({
      grant_type: "urn:ietf:params:oauth:grant-type:device_code",
      device_code: start.device_code,
    });
    if (answer.refresh_token) {
      saveRefreshToken(answer.refresh_token);
      cached = null;
      const me = await graphGet<{ mail?: string; userPrincipalName?: string }>(
        "/me?$select=mail,userPrincipalName",
      );
      const who = (me.mail ?? me.userPrincipalName ?? "").toLowerCase();
      console.log(`Signed in. The suite can now read this mailbox (token kept in ${config.mail.graphTokenFile}).`);
      if (config.mail.base && who && who !== config.mail.base) {
        console.warn(`Note: you signed in to a different mailbox than E2E_MAIL_BASE; the test emails go to E2E_MAIL_BASE.`);
      }
      return;
    }
    if (answer.error === "slow_down") wait += 5000;
    else if (answer.error !== "authorization_pending") {
      throw new Error(`sign-in failed: ${answer.error ?? "no reason given"}`);
    }
  }
  throw new Error("sign-in timed out: run npm run mail:login again");
}

// CLI: npm run mail:login
const invokedDirectly =
  typeof process.argv[1] === "string" && /ms-graph\.ts$/.test(process.argv[1]);
if (invokedDirectly) {
  deviceLogin().catch((err: Error) => {
    console.error(`Mailbox sign-in failed: ${err.message}`);
    process.exitCode = 1;
  });
}
