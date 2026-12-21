import { describe, expect, it } from "vitest";
import type { WfExpectedEvent } from "@mckesson/api-types";
import {
  EMPTY_SITE,
  SYSTEM_EVENTS,
  StartFormError,
  buildStartEvent,
  cancelCasePayload,
  contactEmailFromName,
  customerCodeFromName,
  pickFreeSalesforceId,
  salesforceIdFromName,
  playEventPayload,
  playableEvents,
  salesforceNote,
  startAccounts,
  type StartForm,
} from "../consolePayloads";

const offer = (event_type: string, steps: string[], extra: Partial<WfExpectedEvent> = {}) => ({
  event_type,
  status: null,
  description: null,
  sends_values: false,
  sends_identifiers: false,
  for_steps: steps,
  for_needs: [],
  values_template: {},
  identifiers_template: {},
  ...extra,
});

const FORM: StartForm = {
  opportunityId: " 006-1234 ",
  customerType: "independent_pharmacy",
  customerName: "Patel Ophthalmology",
  customerCode: "",
  contactEmail: "dr.patel@example.com",
  npi: "1234567893",
  salesforceId: "001ABCDEFGHJKLMNPQ",
  valuesJson: '{"specialty": "ophthalmology"}',
  sites: [],
};

describe("playableEvents", () => {
  const events = [
    offer("hibcc.hin.issued", ["S02"]),
    offer("okta.user.activated", ["S03"]),
    offer("adapters.npi.looked_up", ["S02"]),
    offer("command_center.case.released", ["S01"]),
  ];

  it("leaves out the events the system or a task answer raises", () => {
    expect(SYSTEM_EVENTS.test("adapters.npi.looked_up")).toBe(true);
    expect(playableEvents(events, new Set()).map((e) => e.event_type)).toEqual([
      "hibcc.hin.issued",
      "okta.user.activated",
    ]);
  });

  it("limits the offers to the ticked steps", () => {
    expect(playableEvents(events, new Set(["S03"])).map((e) => e.event_type)).toEqual([
      "okta.user.activated",
    ]);
  });
});

describe("the events it builds", () => {
  it("adds the values and identifiers an event has to carry, and a fresh dedupe key", () => {
    const payload = playEventPayload(
      "o1",
      offer("hibcc.hin.issued", ["S02"], {
        status: "issued",
        sends_values: true,
        sends_identifiers: true,
        values_template: { npi: "1" },
        identifiers_template: { hin: "H1" },
      }),
    ) as Record<string, unknown>;
    expect(payload).toMatchObject({
      event_type: "hibcc.hin.issued",
      subject: { onboarding_id: "o1" },
      status: "issued",
      values: { npi: "1" },
      identifiers: { hin: "H1" },
    });
    expect(String(payload.dedupe_key)).toMatch(/^test-console:/);
  });

  it("cancels a case with the command-center event and a reason", () => {
    expect(cancelCasePayload("o1")).toMatchObject({
      event_type: "command_center.onboarding.cancelled",
      subject: { onboarding_id: "o1" },
      reason: "terminated_by_person",
    });
  });
});

describe("buildStartEvent", () => {
  it("builds the start event as POST /events takes it", () => {
    expect(buildStartEvent("salesforce.opportunity.secure_voc", FORM)).toMatchObject({
      event_type: "salesforce.opportunity.secure_voc",
      subject: { opportunity_id: "006-1234" },
      customer_type: "independent_pharmacy",
      tenant: { name: "Patel Ophthalmology", salesforce_account_id: "001ABCDEFGHJKLMNPQ" },
      contact: { email: "dr.patel@example.com" },
      values: { specialty: "ophthalmology" },
      accounts: [],
      identifiers: { npi: "1234567893" },
    });
  });

  it("sends the customer code only when there is one", () => {
    const withCode = buildStartEvent("e", { ...FORM, customerCode: " PATEL_1 " }) as {
      tenant: Record<string, unknown>;
    };
    expect(withCode.tenant.code).toBe("PATEL_1");
    const without = buildStartEvent("e", FORM) as { tenant: Record<string, unknown> };
    expect("code" in without.tenant).toBe(false);
  });

  it.each([
    ["No start event type is configured", () => buildStartEvent(null, FORM)],
    ["not valid JSON", () => buildStartEvent("e", { ...FORM, valuesJson: "{" })],
    [
      "Salesforce Account id is required",
      () => buildStartEvent("e", { ...FORM, salesforceId: " " }),
    ],
    ["organization NPI is required", () => buildStartEvent("e", { ...FORM, npi: "" })],
  ])("refuses a form with a problem: %s", (message, build) => {
    expect(build).toThrow(StartFormError);
    expect(build).toThrow(message.split(":")[0]);
  });
});

describe("startAccounts", () => {
  it("makes no accounts without child sites", () => {
    expect(startAccounts("Patel", [{ ...EMPTY_SITE }])).toEqual([]);
  });

  it("makes the parent and one child for each filled-in site, leaving out what is empty", () => {
    const accounts = startAccounts("Patel", [
      {
        ...EMPTY_SITE,
        name: "Site A",
        sf: "001A",
        city: "Austin",
        dea: "AB1234563",
        licState: "TX",
      },
    ]);
    expect(accounts).toEqual([
      { key: "parent", name: "Patel" },
      {
        key: "site_1",
        name: "Site A",
        parent: "parent",
        salesforce_id: "001A",
        address: { city: "Austin" },
        dea_number: "AB1234563",
        license_state: "TX",
      },
    ]);
  });

  it("names the site that is missing its name or its Salesforce id", () => {
    expect(() => startAccounts("P", [{ ...EMPTY_SITE, sf: "001A" }])).toThrow(
      "Child site 1 has no name",
    );
    expect(() => startAccounts("P", [{ ...EMPTY_SITE, name: "B" }])).toThrow(
      "Child site 1 (B) needs its Salesforce Account id",
    );
  });
});

describe("the Salesforce id checks", () => {
  it("says what an id means for the customer field and for a site", () => {
    const customer = {
      id: "x",
      kind: "customer" as const,
      name: "Patel",
      opportunity_id: null,
      onboardings: 2,
    };
    expect(salesforceNote(customer, "customer")).toMatchObject({ tone: "warn" });
    expect(salesforceNote(customer, "customer").text).toContain("2 onboardings");
    expect(salesforceNote(customer, "site")).toMatchObject({ tone: "bad" });
    expect(salesforceNote({ ...customer, kind: "new" }, "site")).toMatchObject({ tone: "ok" });
    expect(
      salesforceNote({ ...customer, kind: "account", opportunity_id: "006-1" }, "customer").text,
    ).toContain("an account of onboarding 006-1");
  });

  it("picks an id nobody has, asking the worker for each candidate", async () => {
    const asked: string[] = [];
    const id = await pickFreeSalesforceId(async (candidate) => {
      asked.push(candidate);
      return asked.length === 3;
    });
    expect(id).toBe(asked[2]);
    expect(id).toMatch(/^001[A-Z0-9]{15}$/);
  });

  it("gives up with an empty id after eight taken candidates", async () => {
    expect(await pickFreeSalesforceId(async () => false)).toBe("");
  });
});

describe("customerCodeFromName", () => {
  it("makes the code of a name: words joined by _, a number joined to the word before", () => {
    expect(customerCodeFromName("Mother Mary KA 01")).toBe("C_MOTHER_MARY_KA01");
    expect(customerCodeFromName("  Patel  Ophthalmology ")).toBe("C_PATEL_OPHTHALMOLOGY");
    expect(customerCodeFromName("???")).toBe("");
    expect(customerCodeFromName("A".repeat(40)).length).toBe(25);
  });
});

describe("salesforceIdFromName", () => {
  it("is 001_ and the words of the name, whatever its case and spaces", () => {
    expect(salesforceIdFromName("Mother Mary KA 01")).toBe("001_MOTHER_MARY_KA01");
    expect(salesforceIdFromName("  mother   mary ka 01 ")).toBe("001_MOTHER_MARY_KA01");
    expect(salesforceIdFromName("")).toBe("");
  });
});

describe("contactEmailFromName", () => {
  it("is contact@ and the words of the name under example.com", () => {
    expect(contactEmailFromName("Mother Mary KA 01")).toBe("contact@mother-mary-ka01.example.com");
    expect(contactEmailFromName("???")).toBe("");
  });
});
