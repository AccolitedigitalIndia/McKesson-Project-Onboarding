// Every field on the working board, placed in its category.
//  - Red stickies are things the customer types or picks (customerAsks).
//  - Blue stickies are filled in before the customer arrives, by the sales rep or by LexisNexis.
//    They show as a review ("Pre-populated by ..."), so the customer confirms them instead of typing.
// The wizard turns each page into a quiz: pre-populated items first, then one question per screen.

import type { Answers, Ask, DocSlot, StepId } from "../types";

export const BY_REP = "Pre-populated by Mike DeGarmo";
export const BY_LEXIS = "Pre-populated by LexisNexis";

const val = (answers: Answers, id: string) => answers[id]?.value ?? "";

type Extra = Partial<
  Pick<Ask, "options" | "placeholder" | "blocker" | "showIf" | "validate" | "later">
> & {
  example?: string;
  why?: string;
  tip?: string;
};

function q(
  id: string,
  page: string,
  stepId: StepId,
  label: string,
  type: Ask["type"],
  e: Extra = {},
): Ask {
  return {
    id,
    page,
    stepId,
    type,
    label,
    required: true,
    why: e.why ?? "McKesson needs this to set up your account.",
    options: e.options,
    placeholder: e.placeholder,
    blocker: e.blocker,
    showIf: e.showIf,
    validate: e.validate,
    later: e.later,
    help: { tip: e.tip ?? "Answer in your own words.", where: [], example: e.example ?? "" },
  };
}

function pre(
  id: string,
  page: string,
  stepId: StepId,
  label: string,
  value: string,
  source: string,
  /** Fixed choices: the answer is picked, not typed. */
  options?: string[],
): Ask {
  return {
    id,
    page,
    stepId,
    type: options ? "radio" : "text",
    ...(options ? { options } : {}),
    label,
    required: true,
    why: "We filled this in for you so you do not have to type it.",
    prefill: { value, source },
    help: {
      tip: "Check it. Confirm it if it is right, or change it.",
      where: [],
      example: value,
    },
  };
}

const YNS = ["Yes", "No", "Not sure"];

export const CUSTOMER_ASKS: Ask[] = [
  // ── General practice info ──
  q("legalAddress", "situation", "situation", "Legal address (sold-to)", "text", {
    example: "415 Medical Center Drive, San Francisco, CA 94102",
    why: "This is the address on your tax and state records.",
  }),
  q("billingAddress", "situation", "situation", "Billing address", "text", {
    example: "PO Box 120, San Francisco, CA 94102",
    why: "Invoices and statements go here.",
  }),
  q("website", "situation", "situation", "Website address", "text", {
    example: "www.patel-eye.example",
    placeholder: "www.yourpractice.com",
  }),
  q(
    "hinStatus",
    "practice-contacts",
    "situation",
    "Has your HIN / HIDA number been issued?",
    "radio",
    {
      options: ["Yes, I have it", "Not issued yet"],
      tip: "The Health Industry Number identifies your practice. Some practices do not have one yet.",
      later: {
        option: "Not issued yet",
        text: "That's fine. You'll need to come back and add it once it's issued. We'll remind you, and you can submit the rest now.",
      },
    },
  ),
  q("hin", "practice-contacts", "situation", "HIN / HIDA number", "text", {
    example: "HIN 1234567",
    showIf: (answers) => val(answers, "hinStatus") !== "Not issued yet",
  }),
  q("physicians", "practice-contacts", "situation", "Physicians at this practice", "text", {
    example: "Dr. Amit Patel, Dr. Neha Patel",
  }),

  // ── Purchasing ──
  q("firstOrder", "usage", "usage", "Planned first order date", "text", {
    example: "January 12, 2027",
    placeholder: "Month day, year",
  }),
  q("dscsa", "usage", "usage", "Who is your DSCSA third-party provider?", "text", {
    example: "TraceLink",
    why: "It lets us exchange product tracing data with you.",
  }),
  q("shipToDba", "locations", "locations", "Ship-to DBA company name", "text", {
    example: "Patel Ophthalmology, San Francisco",
    why: "This name goes on the delivery label.",
  }),

  // ── Licensing ──
  q("loa", "license", "license", "Do you have a Letter of Authorization (LOA) on file?", "radio", {
    options: YNS,
    why: "An LOA lets someone act on the practice's behalf for licensing.",
  }),
  q("attestDates", "license", "license", "Attestation date and renewal date", "text", {
    example: "Signed March 3, 2026. Renews March 3, 2027.",
  }),
  q("npi1", "license", "license", "NPI number, Type I (individual)", "text", {
    example: "1234567890",
    validate: (v) => (/^\d{10}$/.test(v.replace(/\s/g, "")) ? null : "An NPI has 10 digits."),
  }),
  q("npi2", "license", "license", "NPI number, Type II (organization)", "text", {
    example: "1098765432",
    validate: (v) => (/^\d{10}$/.test(v.replace(/\s/g, "")) ? null : "An NPI has 10 digits."),
  }),
  q("rems", "license", "license", "Do you take part in any REMS programs?", "radio", {
    options: YNS,
    why: "Some products need a REMS program before we can ship them.",
  }),

  // ── Ownership info ──
  q("estYear", "business", "business", "Month and year the business was established", "text", {
    example: "June 2008",
  }),
  q("ownerYear", "business", "business", "Month and year of current ownership", "text", {
    example: "June 2008",
  }),
  q("ownershipType", "business", "business", "How is the practice owned?", "radio", {
    options: ["Sole proprietor", "Partnership", "LLC", "Corporation", "Other"],
  }),
  q("controllingEntity", "business", "business", "Controlling entity name", "text", {
    example: "Patel Ophthalmology Associates, PC",
  }),
  q("hierarchy", "business", "business", "Corporate hierarchy", "text", {
    example: "Independent practice. No parent company.",
  }),
  q("ownerCount", "business", "business", "Number of owners", "text", { example: "2" }),
  q("ownerPct", "business", "business", "Ownership %", "text", {
    example: "Dr. Amit Patel 60%, Dr. Neha Patel 40%",
  }),
  q("ownerName", "business", "business", "Owner name", "text", { example: "Amit Patel" }),
  q("ownerEmail", "business", "business", "Owner business email", "text", {
    example: "amit@patel-eye.example",
    validate: (v) => (/^\S+@\S+\.\S+$/.test(v) ? null : "Enter an email like name@practice.com."),
  }),
  q("ownerSsn", "business", "business", "Owner SSN, last 4 digits", "text", {
    example: "1234",
    why: "Used only to verify identity. We never ask for the full number here.",
    validate: (v) => (/^\d{4}$/.test(v.trim()) ? null : "Enter exactly 4 digits."),
  }),
  q("companyOwner", "business", "business", "Company owner name", "text", {
    example: "Patel Family Holdings, LLC",
    why: "If a company owns the practice, tell us which one.",
  }),

  // ── AP / Payments ──
  q("payResp", "payment", "payment", "Who is responsible for payment?", "radio", {
    options: ["The practice", "A parent company", "A third party"],
  }),
  q("payerAddress", "payment", "payment", "Payer address", "text", {
    example: "PO Box 120, San Francisco, CA 94102",
  }),
  q("bankName", "payment", "payment", "Bank name", "text", { example: "First Republic Bank" }),
  q("bankAba", "payment", "payment", "Bank ABA routing number", "text", {
    example: "121000248",
    validate: (v) => (/^\d{9}$/.test(v.trim()) ? null : "A routing number has 9 digits."),
  }),
  q("bankAccount", "payment", "payment", "Bank account number", "text", {
    example: "000123456789",
  }),
  q("bankAddress", "payment", "payment", "Bank address", "text", {
    example: "111 Pine Street, San Francisco, CA 94111",
  }),
  q("bankPhone", "payment", "payment", "Bank phone number", "text", { example: "(415) 555-0199" }),
  q("taxExempt", "payment", "payment", "Is your practice tax exempt?", "radio", {
    options: ["Yes", "No"],
    why: "If yes, we will ask you for the certificate in Financial documents.",
  }),
  q("statementTerms", "payment", "payment", "How often do you want statements?", "radio", {
    options: ["Weekly", "Every two weeks", "Monthly"],
  }),

  // ── Rebate processing ──
  q("rebatePay", "rebate", "payment", "How should we pay your rebates?", "radio", {
    options: ["Check", "ACH deposit", "Credit to my account"],
  }),

  // ── System access ──
  q("connectUsers", "access", "contacts", "Who needs McKesson Connect access?", "text", {
    example: "Marcus Webb, Priya Nair",
    why: "These people can place orders online.",
  }),
  q("centerUsers", "access", "contacts", "Who needs Customer Center access?", "text", {
    example: "Priya Nair",
    why: "These people can see invoices and statements.",
  }),
];

const OWNER_CHANGED = (answers: Answers) => {
  const v = val(answers, "ownerChange");
  return /brand new|ownership change/i.test(v) && !/no ownership change/i.test(v);
};

/** Filled in by the sales rep or LexisNexis. The customer confirms these. */
export const PREPOPULATED_ASKS: Ask[] = [
  // General practice info
  pre(
    "specialty",
    "situation",
    "situation",
    "Specialty / Segment",
    "Ophthalmology (retina)",
    BY_LEXIS,
  ),
  pre("sites", "situation", "situation", "Number of sites", "1", BY_REP),
  pre("channel", "situation", "situation", "BU / Channel", "Physician office", BY_REP),
  pre(
    "newExisting",
    "situation",
    "situation",
    "New to McKesson or existing",
    "New to McKesson",
    BY_REP,
    ["New to McKesson", "Existing McKesson customer"],
  ),
  pre(
    "ownerChange",
    "situation",
    "situation",
    "Brand new or existing business, with or without an ownership change",
    "Existing business, no ownership change",
    BY_REP,
    [
      "Brand new business",
      "Existing business, no ownership change",
      "Existing business, with an ownership change",
    ],
  ),
  pre("requestType", "situation", "situation", "Account request type", "New account", BY_REP, [
    "New account",
    "Change to an existing account",
  ]),
  pre("accountType", "situation", "situation", "Account type", "Sold-to and ship-to", BY_REP, [
    "Sold-to and ship-to",
    "Ship-to only",
  ]),
  pre("hierarchyRep", "situation", "situation", "Account hierarchy", "Standalone account", BY_REP, [
    "Standalone account",
    "Part of a parent company",
  ]),
  pre(
    "parentName",
    "situation",
    "situation",
    "Parent company legal name",
    "None. Independent practice.",
    BY_REP,
  ),
  pre(
    "parentAcct",
    "situation",
    "situation",
    "Parent company McKesson account number",
    "Not applicable",
    BY_REP,
  ),
  pre(
    "primaryContact",
    "situation",
    "situation",
    "Primary contact name, title, phone and email",
    "Dr. Amit Patel, Practice owner, (415) 555-0100, amit@patel-eye.example",
    BY_REP,
  ),
  pre("mvp", "situation", "situation", "MVP agreement", "Not enrolled", BY_REP),
  pre("cot", "situation", "situation", "COT conversion", "No", BY_REP),
  pre("goLive", "situation", "situation", "Go live", "Target: January 12, 2027", BY_REP),

  // Purchasing
  pre("productType", "usage", "usage", "Product type", "Specialty pharmaceuticals", BY_REP),
  pre("estSpend", "usage", "usage", "Estimated spend", "$25,000 per month", BY_REP),
  pre(
    "usageHistory",
    "usage",
    "usage",
    "Usage history",
    "12 months on file from your sales rep",
    BY_REP,
  ),
  pre("pricing", "usage", "usage", "Pricing proposal", "Proposal sent November 18", BY_REP),
  pre(
    "wholesale",
    "usage",
    "usage",
    "Wholesale history",
    "Buys through a regional wholesaler today",
    BY_REP,
  ),
  pre(
    "prevDistributor",
    "usage",
    "usage",
    "Previous distributor affiliation",
    "Regional Medical Supply",
    BY_REP,
  ),
  pre("prevGpo", "usage", "usage", "Previous GPO affiliation", "None", BY_REP),
  pre("gpoType", "usage", "usage", "GPO type", "Not applicable", BY_REP),
  pre("midAccount", "usage", "usage", "MID account", "MID-100234", BY_REP),
  pre("midProgram", "usage", "usage", "MID program type", "Specialty", BY_REP),
  pre("midType", "usage", "usage", "MID type", "Standard", BY_REP),
  pre("ikm", "usage", "usage", "IKM", "Not requested", BY_REP),
  pre("lynx", "usage", "usage", "Lynx", "Not requested", BY_REP),
  pre("retinaOs", "usage", "usage", "RetinaOS", "Requested", BY_REP),
  pre("glide", "usage", "usage", "Glide", "Not requested", BY_REP),
  pre("ediRep", "usage", "usage", "EDI", "Not requested", BY_REP),

  // Rebate processing
  pre(
    "rebateContact",
    "rebate",
    "payment",
    "How should we contact you about rebates?",
    "Email",
    BY_REP,
    ["Email", "Phone", "Mail"],
  ),
];

/** The extra documents on the board that are not already a document slot. */
export const EXTRA_DOCS: DocSlot[] = [
  {
    id: "lineOfCredit",
    page: "docs-financial",
    stepId: "financial-docs",
    title: "Available line of credit",
    what: "A statement or letter that shows the credit line you have available.",
    period: "Most recent",
    example: "A bank letter that lists your approved line of credit.",
    where: "Your bank or lender, or their online portal.",
    why: "It helps us set a fair credit limit.",
  },
  {
    id: "businessBank",
    page: "docs-financial",
    stepId: "financial-docs",
    title: "Business bank statement",
    what: "Your most recent business bank statement.",
    period: "Last 3 months",
    example: "A PDF statement with the balance showing.",
    where: "Your bank's online portal.",
    why: "It confirms your business can cover its purchases.",
  },
  {
    id: "taxReturns",
    page: "docs-financial",
    stepId: "financial-docs",
    title: "Tax returns",
    what: "Your business tax return.",
    period: "Last full year",
    example: "Form 1120 or Form 1065, all pages.",
    where: "Your accountant or tax software.",
    why: "It confirms the figures on your financial statements.",
  },
  {
    id: "taxExemptCert",
    page: "docs-financial",
    stepId: "financial-docs",
    title: "Tax exempt certificate",
    what: "The certificate that shows your practice is tax exempt.",
    period: "Current",
    example: "A state sales tax exemption certificate.",
    where: "Your state tax office.",
    why: "It lets us leave sales tax off your invoices.",
    showIf: (a) => val(a, "taxExempt") === "Yes",
  },
  // Only for a brand-new practice or a change of owner.
  ...(
    [
      [
        "personalBank",
        "Personal bank statement",
        "A recent statement for the owner's personal account.",
      ],
      [
        "brokerage",
        "Brokerage or investment account statement",
        "A recent statement for an investment account.",
      ],
      ["projections", "Financial projections", "A simple forecast for the first year."],
      ["signedLoi", "Signed LOI", "The signed letter of intent for the purchase."],
      [
        "buySell",
        "Fully executed buy-sell agreement",
        "The signed agreement for the change of ownership.",
      ],
    ] as const
  ).map<DocSlot>(([id, title, what]) => ({
    id,
    page: "docs-financial",
    stepId: "financial-docs",
    title,
    what,
    period: "Most recent",
    example: "A PDF or clear photo.",
    where: "The owner, your accountant or your attorney.",
    why: "A new practice or a new owner has no history yet, so these stand in for it.",
    showIf: OWNER_CHANGED,
  })),
];
