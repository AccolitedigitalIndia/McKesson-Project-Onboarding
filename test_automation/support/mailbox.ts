import { config } from "./config";
import { randomBytes } from "node:crypto";
import { graphConfigured, graphGet } from "./ms-graph";

// The test mailbox: real addresses the suite invites, and the emails Okta and OnBoard send them
// (activation links, sign-in and reset codes).
//
// The QA Okta org accepts only @bounteous.com invitees, so each test user is a plus-alias of one
// real Bounteous address (E2E_MAIL_BASE):
//   first.last+e2e-<prefix>-<id>@bounteous.com
// Outlook delivers every alias to first.last's mailbox, keeping the alias in the "To" line, and the
// suite reads it through Microsoft Graph (support/ms-graph.ts). Every address is new (time + random
// id), and before its first invitation it is checked against Okta and the database
// (assertAddressUnused). The Okta clean-up removes these aliases, never the real people.
//
// Only the messages sent to the test's own alias are opened: the suite lists recent messages by
// recipient and date, and reads the body of the matching one only.

export const SKIP_NO_ALIAS =
  "needs E2E_MAIL_BASE: the Bounteous address the test aliases are made from";
export const SKIP_NO_MAILBOX =
  "needs the test mailbox: set E2E_MAIL_BASE and MS_GRAPH_CLIENT_ID, then run npm run mail:login once";

const [baseLocal = "", baseDomain = ""] = config.mail.base.split("@");

/** True when the suite can make test addresses (E2E_MAIL_BASE is set). */
export const aliasEnabled = /^[a-z0-9._-]+$/.test(baseLocal) && /^[a-z0-9.-]+\.[a-z]+$/.test(baseDomain);
/** True when the suite can also read their emails (Graph is set up). */
export const mailboxEnabled = aliasEnabled && graphConfigured();

export interface MailInbox {
  /** The part after "+", e.g. e2e-reset-mbx3k2a91f. */
  tag: string;
  email: string;
}

export interface MailMessage {
  id: string;
  tag: string;
  subject?: string;
  from?: string;
  html?: string;
  text?: string;
  timestamp: number;
}

// Addresses made by this process and not yet invited: checked once, before their first invitation.
const unchecked = new Set<string>();

/**
 * A new, never-used alias: <base>+e2e-<prefix>-<id>@<domain>. Without E2E_MAIL_BASE it returns a
 * placeholder that never receives mail (<tag>@example.invalid), so a spec can still be loaded and
 * skip its tests (guard them with aliasEnabled / mailboxEnabled).
 */
export function newInbox(prefix: string): MailInbox {
  const id = `${Date.now().toString(36)}${randomBytes(2).toString("hex")}`;
  const tag = `e2e-${prefix}-${id}`.toLowerCase().replace(/[^a-z0-9._-]+/g, "-");
  if (!aliasEnabled) return { tag, email: `${tag}@example.invalid` };
  const email = `${baseLocal}+${tag}@${baseDomain}`;
  unchecked.add(email);
  return { tag, email };
}

/**
 * Before the first invitation of an address made by newInbox(): makes sure it is not in use.
 * Called by support/invitation.ts for every invitation; other addresses pass untouched.
 */
export async function checkBeforeFirstInvite(email: unknown): Promise<void> {
  if (typeof email !== "string" || !unchecked.delete(email.toLowerCase())) return;
  await assertAddressUnused(email);
}

/** Throws when Okta or the OnBoard database already knows `email`. Skips a store it cannot read. */
export async function assertAddressUnused(email: string): Promise<void> {
  const where: string[] = [];
  if (config.okta.adminToken) {
    const search = `profile.login eq "${email}" or profile.email eq "${email}"`;
    const res = await fetch(
      `${config.okta.orgUrl}/api/v1/users?limit=1&search=${encodeURIComponent(search)}`,
      { headers: { Authorization: `SSWS ${config.okta.adminToken}`, Accept: "application/json" } },
    );
    if (res.ok && ((await res.json()) as unknown[]).length > 0) where.push("Okta");
  }
  if (config.database.url && (await inDatabase(email))) where.push("the OnBoard database");
  if (where.length) {
    const tag = email.split("@")[0]?.split("+")[1];
    throw new Error(
      `The test address ${tag ? `+${tag}` : "given"} already exists in ${where.join(" and ")}: use a new one`,
    );
  }
}

let dbWarned = false;
async function inDatabase(email: string): Promise<boolean> {
  try {
    const { default: pg } = await import("pg");
    const url = config.database.url!;
    // Encrypted when the server offers it, like libpq's default (sslmode=prefer): the QA database
    // refuses plain connections. The certificate is not checked (a read-only lookup over a tunnel).
    const connect = async (ssl: boolean) => {
      const c = new pg.Client({
        connectionString: url,
        connectionTimeoutMillis: 10_000,
        ...(ssl ? { ssl: { rejectUnauthorized: false } } : {}),
      });
      await c.connect();
      return c;
    };
    const wantsPlain = /[?&]sslmode=disable\b/i.test(url);
    const client = await connect(!wantsPlain).catch((err: Error) => {
      if (!wantsPlain && /does not support SSL/i.test(err.message)) return connect(false);
      throw err;
    });
    try {
      await client.query("BEGIN READ ONLY");
      const r = await client.query('select 1 from onboard."user" where lower(email) = lower($1) limit 1', [email]);
      await client.query("ROLLBACK");
      return (r.rowCount ?? 0) > 0;
    } finally {
      await client.end();
    }
  } catch (err) {
    if (!dbWarned) {
      dbWarned = true;
      console.warn(`[mailbox] database check skipped: ${(err as Error).message.split("\n")[0]}`);
    }
    return false;
  }
}

interface GraphRecipient {
  emailAddress?: { address?: string };
}
interface GraphListItem {
  id: string;
  receivedDateTime: string;
  toRecipients?: GraphRecipient[];
  ccRecipients?: GraphRecipient[];
}
interface GraphMessage {
  id: string;
  subject?: string;
  receivedDateTime: string;
  from?: GraphRecipient;
  body?: { contentType?: string; content?: string };
}

let folderPath: Promise<string> | null = null;
/** /me/messages, or the messages of E2E_MAIL_FOLDER when it is set. */
function messagesPath(): Promise<string> {
  folderPath ??= (async () => {
    const name = config.mail.folder;
    if (!name) return "/me/messages";
    const found = await graphGet<{ value: { id: string }[] }>(
      `/me/mailFolders?$filter=displayName eq '${name.replace(/'/g, "''")}'&$select=id`,
    );
    const id = found.value[0]?.id;
    if (!id) throw new Error(`No Outlook folder named "${name}" (E2E_MAIL_FOLDER)`);
    return `/me/mailFolders/${id}/messages`;
  })();
  return folderPath;
}

const sentTo = (m: GraphListItem, email: string) =>
  [...(m.toRecipients ?? []), ...(m.ccRecipients ?? [])].some(
    (r) => r.emailAddress?.address?.toLowerCase() === email,
  );

/**
 * Waits for the newest email to `inbox` received at or after `receivedAfter`. Polls every 3 seconds.
 * Throws "No email to ..." when none arrives in time (some specs expect exactly that).
 */
export async function waitForEmail(
  inbox: MailInbox,
  { receivedAfter, timeoutMs = 120_000 }: { receivedAfter: Date; timeoutMs?: number },
): Promise<MailMessage> {
  if (!mailboxEnabled) throw new Error(SKIP_NO_MAILBOX);
  // Graph keeps whole seconds: compare from the start of that second.
  const since = new Date(Math.floor(receivedAfter.getTime() / 1000) * 1000).toISOString().replace(".000Z", "Z");
  const path = await messagesPath();
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    const list = await graphGet<{ value: GraphListItem[] }>(
      `${path}?$filter=receivedDateTime ge ${since}&$orderby=receivedDateTime desc&$top=50` +
        `&$select=id,receivedDateTime,toRecipients,ccRecipients`,
    );
    const hit = list.value.find((m) => sentTo(m, inbox.email));
    if (hit) {
      const m = await graphGet<GraphMessage>(
        `/me/messages/${hit.id}?$select=id,subject,from,body,receivedDateTime`,
        { Prefer: 'outlook.body-content-type="html"' },
      );
      const html = m.body?.content ?? "";
      return {
        id: m.id,
        tag: inbox.tag,
        subject: m.subject,
        from: m.from?.emailAddress?.address,
        html,
        text: htmlToText(html),
        timestamp: Date.parse(m.receivedDateTime),
      };
    }
    await new Promise((r) => setTimeout(r, 3_000));
  }
  throw new Error(`No email to the +${inbox.tag} alias arrived within ${timeoutMs / 1000} s`);
}

// ---- Reading an email: the activation link, the token in it, a 6-digit code ----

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

/** The visible text of an HTML email (no styles, scripts or tags). */
export function htmlToText(html: string): string {
  return decodeEntities(
    html
      .replace(/<(style|script|head)\b[\s\S]*?<\/\1>/gi, " ")
      .replace(/<br\s*\/?>|<\/(p|div|tr|li|h\d)>/gi, "\n")
      .replace(/<[^>]+>/g, " "),
  )
    .replace(/[ \t]+/g, " ")
    .replace(/\s*\n\s*/g, "\n")
    .trim();
}

/** Microsoft Defender may wrap links (…safelinks.protection.outlook.com/?url=<real link>). */
function unwrapSafeLink(href: string): string {
  try {
    const u = new URL(href);
    if (/\.safelinks\.protection\.outlook\.com$/i.test(u.hostname)) return u.searchParams.get("url") ?? href;
  } catch {
    // not a URL
  }
  return href;
}

// The <a href> links in an HTML email, with their visible text.
function htmlLinks(html: string): Link[] {
  const links: Link[] = [];
  const anchor = /<a\b[^>]*?\bhref\s*=\s*(["'])(.*?)\1[^>]*>([\s\S]*?)<\/a>/gi;
  for (const m of html.matchAll(anchor)) {
    const text = decodeEntities(m[3]!.replace(/<[^>]+>/g, " "))
      .replace(/\s+/g, " ")
      .trim();
    links.push({ href: unwrapSafeLink(decodeEntities(m[2]!.trim())), text });
  }
  return links;
}

// URLs in a plain-text email (no link text there).
function textLinks(text: string): Link[] {
  return [...text.matchAll(/https?:\/\/[^\s<>"')\]]+/g)].map((m) => ({ href: unwrapSafeLink(m[0]), text: "" }));
}

/** The 6-digit code in an Okta email (subject or body). */
export function codeIn(mail: { subject?: string; text?: string }): string {
  return `${mail.subject ?? ""} ${mail.text ?? ""}`.match(/\b(\d{6})\b/)![1]!;
}

/**
 * The activation link in the Okta activation email. Okta's default "Welcome to
 * Okta!" email labels it "Activate Okta Account" and points it at
 * <org>/tokens/<token>/verify; a custom template may say "Activate Account" or
 * link to /welcome/<token> or ?token=<token>. Matches the label first, then
 * the link's shape.
 */
export function activationLink(email: MailMessage): string {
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
