import { config } from "./config";
import { request } from "@playwright/test";
import "./env";

// testmail.app (https://testmail.app): a real inbox the suite can read, so a
// test can pick up the Okta activation email an invitation sends. The free
// plan allows 100 emails a month.
//
// Needs two environment variables (never commit them):
//   TESTMAIL_API_KEY     the API key (testmail.app console)
//   TESTMAIL_NAMESPACE   your namespace; addresses are
//                        <namespace>.<tag>@inbox.testmail.app, and every run
//                        uses a new tag, so it never sees an older email.
//
// Uses testmail.app's JSON API through Playwright's request client, so no
// extra package is needed. Emails cannot be deleted through the API; they
// expire on their own (after one day on the free plan).

const API = "https://api.testmail.app";
const DOMAIN = "inbox.testmail.app";

export const testmail = {
  apiKey: config.testmail.apiKey,
  namespace: config.testmail.namespace,
};

export const testmailEnabled = !!(testmail.apiKey && testmail.namespace);
export const SKIP_NO_TESTMAIL =
  "needs a testmail.app inbox: set TESTMAIL_API_KEY and TESTMAIL_NAMESPACE";

export interface TestmailInbox {
  tag: string;
  email: string;
}

// A new, never-used address: <namespace>.<prefix>-<timestamp>@inbox.testmail.app.
export function newTestmailInbox(prefix: string): TestmailInbox {
  const tag = `${prefix}-${Date.now()}${Math.floor(Math.random() * 1000)}`.toLowerCase();
  return { tag, email: `${testmail.namespace}.${tag}@${DOMAIN}`.toLowerCase() };
}

export interface TestmailEmail {
  id: string;
  tag: string;
  subject?: string;
  from?: string;
  html?: string;
  text?: string;
  timestamp: number;
}

interface TestmailResponse {
  result: "success" | "fail";
  message: string | null;
  count: number;
  emails: TestmailEmail[];
}

/**
 * Waits for the first email to `inbox` received after `receivedAfter`.
 * Polls testmail.app every 3 seconds.
 */
export async function waitForEmail(
  inbox: TestmailInbox,
  { receivedAfter, timeoutMs = 120_000 }: { receivedAfter: Date; timeoutMs?: number },
): Promise<TestmailEmail> {
  const ctx = await request.newContext({ baseURL: API });
  try {
    const deadline = Date.now() + timeoutMs;
    // The JSON API takes the key as a query parameter (it ignores a Bearer header).
    const query = new URLSearchParams({
      apikey: testmail.apiKey,
      namespace: testmail.namespace,
      tag: inbox.tag,
      timestamp_from: String(receivedAfter.getTime()),
      limit: "1",
    });
    while (Date.now() < deadline) {
      // A network error names the URL, which carries the key: redact it.
      const res = await ctx.get(`/api/json?${query}`).catch((err: Error) => {
        throw new Error(
          `testmail.app request failed: ${err.message.split(testmail.apiKey).join("<redacted>")}`,
        );
      });
      if (!res.ok()) {
        throw new Error(`testmail.app request failed: HTTP ${res.status()}`);
      }
      const body = (await res.json()) as TestmailResponse;
      if (body.result !== "success") {
        throw new Error(`testmail.app refused the request: ${body.message ?? "no reason given"}`);
      }
      if (body.emails.length > 0) return body.emails[0]!;
      await new Promise((r) => setTimeout(r, 3_000));
    }
    throw new Error(`No email to ${inbox.email} arrived within ${timeoutMs / 1000} s`);
  } finally {
    await ctx.dispose();
  }
}

interface Link {
  href: string;
  text: string;
}

function decodeEntities(s: string): string {
  return s
    .replace(/&amp;/g, "&")
    .replace(/&quot;/g, '"')
    .replace(/&#39;|&apos;/g, "'")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&nbsp;/g, " ");
}

// The <a href> links in an HTML email, with their visible text.
function htmlLinks(html: string): Link[] {
  const links: Link[] = [];
  const anchor = /<a\b[^>]*?\bhref\s*=\s*(["'])(.*?)\1[^>]*>([\s\S]*?)<\/a>/gi;
  for (const m of html.matchAll(anchor)) {
    const text = decodeEntities(m[3]!.replace(/<[^>]+>/g, " "))
      .replace(/\s+/g, " ")
      .trim();
    links.push({ href: decodeEntities(m[2]!.trim()), text });
  }
  return links;
}

// URLs in a plain-text email (no link text there).
function textLinks(text: string): Link[] {
  return [...text.matchAll(/https?:\/\/[^\s<>"')\]]+/g)].map((m) => ({ href: m[0], text: "" }));
}

/**
 * The activation link in the Okta activation email. Okta's default "Welcome to
 * Okta!" email labels it "Activate Okta Account" and points it at
 * <org>/tokens/<token>/verify; a custom template may say "Activate Account" or
 * link to /welcome/<token> or ?token=<token>. Matches the label first, then
 * the link's shape.
 */
/** The 6-digit code in an Okta email (subject or body). */
export function codeIn(mail: { subject?: string; text?: string }): string {
  return `${mail.subject ?? ""} ${mail.text ?? ""}`.match(/\b(\d{6})\b/)![1]!;
}

export function activationLink(email: TestmailEmail): string {
  const links = [...htmlLinks(email.html ?? ""), ...textLinks(email.text ?? "")].filter((l) =>
    /^https?:\/\//i.test(l.href),
  );
  const byText = links.find((l) => /\bactivate\b.*\baccount\b/i.test(l.text));
  const byShape = links.find((l) =>
    /\/tokens\/[^/]+\/verify|[?&](token|activationToken)=|\/welcome\/[^/]+|\/activate/i.test(
      l.href,
    ),
  );
  const found = byText ?? byShape;
  if (!found) {
    throw new Error(
      `No activation link in the email "${email.subject ?? ""}" (${links.length} links)`,
    );
  }
  return found.href;
}

/**
 * The activation token from an activation link: the segment after /tokens/
 * (Okta's default email), a `token` query parameter, or the last path segment
 * (/welcome/<token>).
 */
export function activationToken(link: string): string {
  const url = new URL(link);
  const segments = url.pathname.split("/").filter(Boolean);
  const afterTokens = segments.indexOf("tokens");
  if (afterTokens >= 0 && segments[afterTokens + 1]) {
    return decodeURIComponent(segments[afterTokens + 1]!);
  }
  const fromQuery = url.searchParams.get("token") ?? url.searchParams.get("activationToken");
  if (fromQuery) return fromQuery;
  const last = segments.pop();
  if (!last || /^(activate|welcome|verify)$/i.test(last)) {
    throw new Error(`No activation token in the link ${url.origin}${url.pathname}`);
  }
  return decodeURIComponent(last);
}
