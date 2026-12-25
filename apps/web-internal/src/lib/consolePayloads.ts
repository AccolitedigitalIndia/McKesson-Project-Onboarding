/**
 * The Workflow Test Console's pure logic: the events it builds (the start event, the events it
 * plays) and the checks on the start form. No network, no React: tested on its own.
 */

import type { WfExpectedEvent, WfSalesforceIdCheck } from "@mckesson/api-types";

/** Events the system raises itself (adapters, timers, milestones, the onboard.* entities) or that a
 *  task answer raises: never offered as "play an event". */
export const SYSTEM_EVENTS = /^(adapters|executor|onboard|workflow|milestone|command_center)\./;

/** What the dedupe key of an event typed in the console looks like. */
export function newDedupeKey(): string {
  return `test-console:${crypto.randomUUID()}`;
}

/** The outside-system events a started step waits for, limited to the ticked steps (none: all). */
export function playableEvents(
  expected: readonly WfExpectedEvent[],
  selectedSteps: ReadonlySet<string>,
): WfExpectedEvent[] {
  return expected.filter(
    (offer) =>
      !SYSTEM_EVENTS.test(offer.event_type) &&
      (selectedSteps.size === 0 || offer.for_steps.some((step) => selectedSteps.has(step))),
  );
}

/** The envelope of one expected event, ready for the payload editor. */
export function playEventPayload(onboardingId: string, offer: WfExpectedEvent): object {
  return {
    event_type: offer.event_type,
    dedupe_key: newDedupeKey(),
    subject: { onboarding_id: onboardingId },
    ...(offer.status ? { status: offer.status } : {}),
    ...(offer.sends_values ? { values: offer.values_template } : {}),
    ...(offer.sends_identifiers ? { identifiers: offer.identifiers_template } : {}),
  };
}

/** Dummy data for the JSON a person types in when a lookup is answered "found": what the system would
 *  return, built from the lookup's own inputs (shown in the task's context), so it matches the
 *  customer. None when the task shows no such input. */
export function lookupAnswerSample(context: Record<string, unknown>): object | null {
  const sample: Record<string, unknown> = {};
  const name = context["Legal name"];
  if (typeof name === "string" && name.trim()) sample.legal_name = name;
  const address = context["Address"];
  if (address && typeof address === "object") sample.address = address;
  const npi = context["Npi"];
  if (typeof npi === "string" && npi.trim()) sample.npi = npi;
  return Object.keys(sample).length > 0 ? sample : null;
}

/** A HIN (Health Industry Number) for the "found" answer of the HIBCC lookup, made from the customer
 *  code (C_MIMS05 gives HINCMIMS05), so the number matches the customer on the screen. */
export function hinSample(tenantCode: string): string {
  const code = tenantCode.replace(/[^A-Za-z0-9]/g, "").toUpperCase();
  return code ? `HIN${code}` : "";
}

/** The event that cancels a case at any step (it cancels the open tasks and timers with it). */
export function cancelCasePayload(onboardingId: string): object {
  return {
    event_type: "command_center.onboarding.cancelled",
    dedupe_key: newDedupeKey(),
    subject: { onboarding_id: onboardingId },
    reason: "terminated_by_person",
    data: { note: "why the case is cancelled" },
  };
}

export interface SiteInput {
  name: string;
  sf: string;
  line1: string;
  city: string;
  state: string;
  zip: string;
  dea: string;
  licState: string;
  licType: string;
}

export const EMPTY_SITE: SiteInput = {
  name: "",
  sf: "",
  line1: "",
  city: "",
  state: "",
  zip: "",
  dea: "",
  licState: "",
  licType: "",
};

export interface StartForm {
  opportunityId: string;
  customerType: string;
  customerName: string;
  customerCode: string;
  contactEmail: string;
  npi: string;
  salesforceId: string;
  valuesJson: string;
  sites: SiteInput[];
}

/** A form problem the person can fix (the message is shown as it is). */
export class StartFormError extends Error {}

type Account = Record<string, unknown>;

/** The parent account and one child account for each filled-in site (none: no accounts). */
export function startAccounts(parentName: string, sites: readonly SiteInput[]): Account[] {
  const filled = sites.filter((site) => Object.values(site).some((v) => v.trim() !== ""));
  if (filled.length === 0) return [];
  const accounts: Account[] = [{ key: "parent", name: parentName.trim() }];
  filled.forEach((raw, index) => {
    const site: SiteInput = {
      name: raw.name.trim(),
      sf: raw.sf.trim(),
      line1: raw.line1.trim(),
      city: raw.city.trim(),
      state: raw.state.trim(),
      zip: raw.zip.trim(),
      dea: raw.dea.trim(),
      licState: raw.licState.trim(),
      licType: raw.licType.trim(),
    };
    if (!site.name) throw new StartFormError(`Child site ${index + 1} has no name.`);
    if (!site.sf) {
      throw new StartFormError(
        `Child site ${index + 1} (${site.name}) needs its Salesforce Account id.`,
      );
    }
    const address = Object.fromEntries(
      (["line1", "city", "state", "zip"] as const)
        .filter((k) => site[k] !== "")
        .map((k) => [k, site[k]]),
    );
    accounts.push({
      key: `site_${index + 1}`,
      name: site.name,
      parent: "parent",
      salesforce_id: site.sf,
      ...(Object.keys(address).length > 0 ? { address } : {}),
      ...(site.dea ? { dea_number: site.dea } : {}),
      ...(site.licState ? { license_state: site.licState } : {}),
      ...(site.licType ? { license_type: site.licType } : {}),
    });
  });
  return accounts;
}

/** The whole start event, exactly as POST /events takes it. Throws StartFormError. */
export function buildStartEvent(startEventType: string | null, form: StartForm): object {
  let values: unknown;
  try {
    values = JSON.parse(form.valuesJson || "{}");
  } catch {
    throw new StartFormError("The values are not valid JSON.");
  }
  if (!startEventType) throw new StartFormError("No start event type is configured.");
  const salesforceId = form.salesforceId.trim();
  if (!salesforceId) {
    throw new StartFormError(
      "The customer's Salesforce Account id is required: it is what makes a returning customer the same customer.",
    );
  }
  const npi = form.npi.trim();
  if (!npi) {
    throw new StartFormError(
      "The organization NPI is required: step S01 looks the organization up by it and cannot finish without it.",
    );
  }
  const code = form.customerCode.trim();
  return {
    event_type: startEventType,
    dedupe_key: newDedupeKey(),
    subject: { opportunity_id: form.opportunityId.trim() },
    customer_type: form.customerType,
    tenant: {
      name: form.customerName.trim(),
      ...(code ? { code } : {}),
      salesforce_account_id: salesforceId,
    },
    contact: { email: form.contactEmail.trim() },
    values,
    accounts: startAccounts(form.customerName, form.sites),
    identifiers: { npi }, // kept unverified until S01 looks it up
  };
}

/** The "values" part the form starts with. */
export function defaultValuesJson(contactEmail: string, legalName: string): string {
  return JSON.stringify(
    {
      specialty: "ophthalmology",
      est_drug_spend: 1250000,
      services: ["technology"],
      location_count: 3,
      existing_customer: false,
      primary_contact_email: contactEmail,
      legal_name: legalName,
      address: { line1: "100 Main St", city: "Austin", state: "TX", zip: "78701" },
    },
    null,
    2,
  );
}

const SF_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ0123456789";

/** A candidate Salesforce Account id: 001 and 15 letters and digits. */
export function randomSalesforceId(): string {
  let id = "001";
  for (let i = 0; i < 15; i++) id += SF_CHARS[Math.floor(Math.random() * SF_CHARS.length)];
  return id;
}

/** A customer name as capital words joined by _, a number joined to the word before it
 * ("Mother Mary KA 01" is MOTHER_MARY_KA01). Empty for a name with no letter or digit. */
function nameWords(name: string): string {
  return name
    .toUpperCase()
    .replace(/[^A-Z0-9]+/g, " ")
    .trim()
    .replace(/ (?=[0-9]+(?: |$))/g, "")
    .replace(/ /g, "_");
}

/** The Salesforce Account id the start form makes from a customer name: 001_ and the name's words
 * (001_MOTHER_MARY_KA01), so it is easy to tell whose it is. Empty for an empty name. */
export function salesforceIdFromName(name: string): string {
  const words = nameWords(name);
  return words ? `001_${words}`.slice(0, 100) : "";
}

/** The opportunity id the start form makes from a customer name: the name's words
 * (MOTHER_MARY_KA01). Empty for an empty name. */
export function opportunityIdFromName(name: string): string {
  return nameWords(name).slice(0, 200);
}

/** The contact email the start form makes from a customer name: contact@ and the name's initials
 * at accolite.com. A word in capitals ("KA") and a number are kept whole, any other word gives its
 * first letter ("Mother Mary KA 01" is contact@mmka01.accolite.com). Empty for a name with no
 * letter or digit. */
export function contactEmailFromName(name: string): string {
  const initials = name
    .split(/[^A-Za-z0-9]+/)
    .filter(Boolean)
    .map((word) =>
      /^[0-9]+$/.test(word) || (word.length > 1 && word === word.toUpperCase()) ? word : word[0],
    )
    .join("")
    .toLowerCase()
    .slice(0, 40);
  return initials ? `contact@${initials}.accolite.com` : "";
}

/** The customer code the start form makes from a customer name: C_ and the name's words
 * (C_MOTHER_MARY_KA01), at most 25 characters. It never starts with OPP_, the prefix of the codes
 * the Runner makes from an opportunity id, which a sender may not choose. Empty for a name with no
 * letter or digit. */
export function customerCodeFromName(name: string): string {
  const words = nameWords(name);
  return words ? `C_${words}`.slice(0, 25).replace(/_+$/g, "") : "";
}

/** An id nobody has: asks `isFree` for up to eight candidates not already on the form. */
export async function pickFreeSalesforceId(
  isFree: (id: string) => Promise<boolean>,
  avoid: readonly string[] = [],
): Promise<string> {
  for (let attempt = 0; attempt < 8; attempt++) {
    const id = randomSalesforceId();
    if (avoid.includes(id)) continue;
    if (await isFree(id)) return id;
  }
  return "";
}

export type NoteTone = "ok" | "warn" | "bad";

/** What the duplicate check says about an id typed into the customer or a site field. */
export function salesforceNote(
  check: WfSalesforceIdCheck,
  field: "customer" | "site",
): { text: string; tone: NoteTone } {
  if (check.kind === "new") return { text: "new: nobody has this id", tone: "ok" };
  if (check.kind === "customer" && field === "customer") {
    const count = check.onboardings;
    return {
      text: `known customer: ${check.name ?? ""} (${count} onboarding${count === 1 ? "" : "s"}). This will be another onboarding of it.`,
      tone: "warn",
    };
  }
  const who =
    check.kind === "customer"
      ? "the customer "
      : `an account of onboarding ${check.opportunity_id ?? ""} `;
  return {
    text: `already used: ${who}${check.name ?? ""}. The start would be refused.`,
    tone: "bad",
  };
}
