// The journey: steps, wizard pages, questions, document slots, agreements, contacts, notifications.
// Rules ("Your Situation answers decide which steps and documents appear") live here too.

import { FEATURES } from "../flags";
import { CUSTOMER_ASKS, EXTRA_DOCS, PREPOPULATED_ASKS, BY_LEXIS, BY_REP } from "./fields";
import type {
  AppNotification,
  Answers,
  Ask,
  Contact,
  DocSlot,
  RoleId,
  SignDoc,
  StepDef,
  StepId,
} from "../types";

export const CUSTOMER = {
  practice: "Patel Ophthalmology",
  city: "San Francisco, CA",
  primaryName: "Dr. Amit Patel",
  goLive: "January 12, 2027",
  sales: {
    name: "Mike DeGarmo",
    role: "Dedicated sales contact",
    phone: "(800) 555-0142",
    email: "mike.degarmo@mckesson.example",
  },
  specialist: {
    name: "Tiffany Ritz",
    role: "24/7 onboarding specialist",
    phone: "(800) 555-0199",
    email: "tiffany.ritz@mckesson.example",
  },
};

export const STEPS: StepDef[] = [
  { id: "invitation", label: "Invitation", phase: "Get started" },
  { id: "welcome", label: "Welcome", phase: "Get started" },
  { id: "situation", label: "About your practice", phase: "Tell us about the practice" },
  {
    id: "controlled",
    label: "Controlled-substance and drop-ship questions",
    phase: "Tell us about the practice",
  },
  { id: "business", label: "Business info", phase: "Tell us about the practice" },
  { id: "usage", label: "Usage and ordering details", phase: "Tell us about the practice" },
  { id: "flags", label: "Program flags", phase: "Tell us about the practice" },
  { id: "payment", label: "Payment and invoice details", phase: "Tell us about the practice" },
  { id: "locations", label: "Locations", phase: "Tell us about the practice" },
  { id: "license", label: "License and DEA entry", phase: "Tell us about the practice" },
  { id: "contacts", label: "Contacts", phase: "Tell us about the practice" },
  { id: "financial-docs", label: "Financial documents", phase: "Documents" },
  { id: "attestation", label: "Attestation upload", phase: "Documents" },
  { id: "review-sign", label: "Review and Sign", phase: "Sign" },
  { id: "gpo-sign", label: "GPO packet", phase: "Sign" },
  { id: "mfr-sign", label: "Manufacturer forms", phase: "Sign" },
  { id: "mfr-email", label: "Separate manufacturer emails", phase: "Sign" },
  { id: "signed", label: "Signing confirmation", phase: "Sign" },
  { id: "submit", label: "Submit", phase: "Finish" },
  { id: "status", label: "Status page", phase: "Finish" },
];

export const STEP_LABEL = Object.fromEntries(STEPS.map((s) => [s.id, s.label])) as Record<
  StepId,
  string
>;

const a = (answers: Answers, id: string) => answers[id]?.value ?? "";

/** Steps that only appear for some answers. */
export function stepApplies(step: StepId, answers: Answers): boolean {
  switch (step) {
    case "attestation":
      return a(answers, "licenseAddr") === "No";
    case "gpo-sign":
      return a(answers, "gpo") === "Yes";
    case "mfr-sign":
    case "mfr-email":
      return a(answers, "mfr") === "Yes";
    default:
      return true;
  }
}

export function stepNotNeededReason(step: StepId): string {
  switch (step) {
    case "attestation":
      return "Only needed if the address on the license differs from the ship-to address.";
    case "gpo-sign":
      return "Only needed if the practice belongs to a GPO.";
    default:
      return "Only needed if the practice buys under manufacturer programs.";
  }
}

// ── Wizard ────────────────────────────────────────────────────────────────────

export const WIZARD_STEPS = [
  { title: "Your team", minutes: 3 },
  { title: "General practice info", minutes: 2 },
  { title: "Purchasing", minutes: 4 },
  { title: "Licensing", minutes: 8 },
  { title: "Ownership info", minutes: 8 },
  { title: "AP / Payments", minutes: 4 },
  { title: "Financial documents", minutes: 8 },
  { title: "Rebate processing", minutes: 2 },
  { title: "System access", minutes: 2 },
  { title: "Credit application", minutes: 6 },
  { title: "GPO enrollment", minutes: 3 },
  { title: "Review and submit", minutes: 4 },
] as const;

export interface WizardPage {
  id: string;
  step: number;
  title: string;
  intro: string;
  kind: "asks" | "contacts" | "docs" | "review" | "team" | "sign";
  stepIds: StepId[];
  /** For "sign" pages: the form signed on this page. */
  signDocId?: string;
  /** For "sign" pages: which packet it belongs to. Credit when not set. */
  signGroup?: "credit" | "gpo";
}

export const PAGES: WizardPage[] = [
  {
    id: "team",
    step: 0,
    title: "Who helps with this application?",
    intro: "Add the people who will help. Each sees only what you give them.",
    kind: "team",
    stepIds: [],
  },
  {
    id: "confirm-info",
    step: 1,
    title: "Confirm what we know",
    intro: "We pulled this from your sales rep and public records. Edit anything that's off.",
    kind: "asks",
    stepIds: ["situation"],
  },
  {
    id: "situation",
    step: 1,
    title: "Your details",
    intro: "A few things only you can tell us.",
    kind: "asks",
    stepIds: ["situation", "business"],
  },
  {
    id: "practice-contacts",
    step: 1,
    title: "A few more details",
    intro: "Your team already covers who we reach and who signs. Just these.",
    kind: "asks",
    stepIds: ["situation", "payment"],
  },
  {
    id: "usage",
    step: 2,
    title: "Purchasing",
    intro: "What you buy, how you order, and what we already know.",
    kind: "asks",
    stepIds: ["usage", "flags"],
  },
  {
    id: "controlled",
    step: 2,
    title: "Ordering and compliance",
    intro: "A few early answers so nothing surprises you later.",
    kind: "asks",
    stepIds: ["controlled"],
  },
  {
    id: "locations",
    step: 2,
    title: "Ship-to",
    intro: "Check the ship-to location we have for you.",
    kind: "asks",
    stepIds: ["locations"],
  },
  {
    id: "license",
    step: 3,
    title: "Licenses",
    intro: "Enter the license details for this site.",
    kind: "asks",
    stepIds: ["license"],
  },
  {
    id: "docs-license",
    step: 3,
    title: "Licensing documents",
    intro: "Copies that prove your licenses are in order.",
    kind: "docs",
    stepIds: ["license", "attestation"],
  },
  {
    id: "business",
    step: 4,
    title: "Ownership info",
    intro: "Who owns the practice and how long it has been in business.",
    kind: "asks",
    stepIds: ["business"],
  },
  {
    id: "payment",
    step: 5,
    title: "AP / Payments",
    intro: "Who pays, how, and where invoices go.",
    kind: "asks",
    stepIds: ["payment"],
  },
  {
    id: "docs-financial",
    step: 6,
    title: "Financial documents",
    intro: "Upload each document to its slot.",
    kind: "docs",
    stepIds: ["financial-docs", "usage"],
  },
  {
    id: "rebate",
    step: 7,
    title: "Rebate processing",
    intro: "How you want rebates paid.",
    kind: "asks",
    stepIds: ["payment"],
  },
  {
    id: "access",
    step: 8,
    title: "System access",
    intro: "Who needs access to McKesson's online tools.",
    kind: "asks",
    stepIds: ["contacts"],
  },
  {
    id: "sign-credit-app",
    step: 9,
    title: "Credit application",
    intro: "Read it in full, then sign.",
    kind: "sign",
    stepIds: [],
    signDocId: "credit-app",
  },
  {
    id: "sign-terms",
    step: 9,
    title: "Terms of sale",
    intro: "Read it in full, then sign.",
    kind: "sign",
    stepIds: [],
    signDocId: "terms",
  },
  {
    id: "sign-ach-auth",
    step: 9,
    title: "ACH authorization",
    intro: "Read it in full, then sign.",
    kind: "sign",
    stepIds: [],
    signDocId: "ach-auth",
  },
  {
    id: "sign-guarantee",
    step: 9,
    title: "Personal guarantee",
    intro: "Optional. Read it in full, then sign if you choose to guarantee.",
    kind: "sign",
    stepIds: [],
    signDocId: "guarantee",
  },
  {
    id: "gpo-enroll",
    step: 10,
    title: "GPO enrollment",
    intro: "Read it in full, then sign.",
    kind: "sign",
    stepIds: [],
    signDocId: "gpo-form",
    signGroup: "gpo",
  },
  {
    id: "review",
    step: 11,
    title: "Review and submit",
    intro: "Check what's left, sign, then send it to McKesson.",
    kind: "review",
    stepIds: ["submit"],
  },
];

export const PAGE_BY_ID = Object.fromEntries(PAGES.map((p) => [p.id, p]));

export function pageForStep(step: StepId): WizardPage | undefined {
  if (step === "submit") return PAGE_BY_ID.review;
  if (step === "contacts") return PAGE_BY_ID.team;
  return PAGES.find((p) => p.stepIds.includes(step));
}

const yes = (v: string) => v === "Yes";

const RAW_ASKS: Ask[] = [
  {
    id: "practiceType",
    page: "situation",
    stepId: "situation",
    type: "radio",
    blocker: true,
    required: true,
    label: "What kind of practice is this site?",
    why: "It tells us which products and forms usually apply.",
    options: ["Physician office", "Pharmacy", "Clinic or surgery center", "Other"],
    prefill: { value: "Physician office", source: BY_REP },
    help: {
      tip: "Pick the closest match. Your specialist can change it later.",
      where: ["Use the type on your state license if unsure."],
      example: "A medical office run by physicians is a “Physician office”.",
    },
  },
  {
    id: "gpo",
    page: "situation",
    stepId: "situation",
    type: "radio",
    required: true,
    label: "Does your practice belong to a group purchasing organization (GPO)?",
    why: "If it does, a GPO signer will be asked to sign a short packet later.",
    options: ["Yes", "No", "Not sure"],
    help: {
      tip: "A GPO negotiates prices for many practices together.",
      where: [
        "Ask whoever manages your purchasing contracts.",
        "Look for a GPO membership letter.",
      ],
      example: "Membership letters name the GPO and your member ID.",
    },
  },
  {
    id: "controlled",
    page: "controlled",
    stepId: "controlled",
    type: "radio",
    blocker: true,
    required: true,
    label: "Will this site order controlled substances?",
    why: "If yes, we need the DEA registration for this site.",
    options: ["Yes", "No"],
    help: {
      tip: "Controlled substances are medicines such as Schedule II–V drugs.",
      where: ["Check your product list or ask the pharmacist in charge."],
      example: "Some pain medicines and sedatives are controlled.",
    },
  },
  {
    id: "dropship",
    page: "controlled",
    stepId: "controlled",
    type: "radio",
    required: true,
    label: "Will any orders be shipped straight to another address?",
    why: "We check that the license covers wherever the order is delivered.",
    options: ["Yes", "No"],
    help: {
      tip: "This is called drop-shipping.",
      where: ["Think of orders sent to a patient, a satellite office or a warehouse."],
      example: "Sending supplies to a second clinic is drop-shipping.",
    },
  },
  {
    id: "mfr",
    page: "controlled",
    stepId: "controlled",
    type: "radio",
    required: true,
    label: "Will this site buy under any manufacturer programs?",
    why: "Some manufacturers need their own forms signed. We show only the ones that apply.",
    options: ["Yes", "No", "Not sure"],
    help: {
      tip: "Manufacturer programs give access to certain products or pricing.",
      where: ["Ask whoever places specialty orders."],
      example: "A specialty drug program that needs enrollment.",
    },
  },
  {
    id: "legalName",
    page: "situation",
    stepId: "business",
    type: "text",
    blocker: true,
    required: true,
    label: "Legal company name",
    why: "It must match your tax and state records so approvals go through.",
    prefill: { value: "Patel Ophthalmology Associates, PC", source: BY_LEXIS },
    help: {
      tip: "Use the name on your tax return.",
      where: ["Look at the top of your tax return or your state registration."],
      example: "Patel Ophthalmology Associates, PC",
    },
  },
  {
    id: "dba",
    page: "situation",
    stepId: "business",
    type: "text",
    required: true,
    label: "Name the public knows you by (DBA)",
    why: "It is the name that appears on labels and deliveries.",
    prefill: { value: "Patel Ophthalmology", source: BY_LEXIS },
    help: {
      tip: "DBA means “doing business as”.",
      where: ["It is the name on your sign or website."],
      example: "Patel Ophthalmology",
    },
  },
  {
    id: "gln",
    page: "situation",
    stepId: "business",
    type: "text",
    blocker: true,
    required: true,
    label: "13-digit Global Location Number (GLN)",
    why: "Your GLN identifies this exact location for ordering and shipping.",
    placeholder: "13 digits",
    prefill: { value: "0850012345674", source: BY_REP },
    help: {
      tip: "A GLN is exactly 13 digits.",
      where: [
        "Look on a past invoice or ask your current supplier.",
        "Your state license does not show it.",
      ],
      example: "0850012345674",
    },
    validate: (v) => {
      const digits = v.replace(/\s/g, "");
      if (!/^\d+$/.test(digits)) return "A GLN has numbers only. Remove any letters or dashes.";
      if (digits.length !== 13)
        return `A GLN has 13 digits. This one has ${digits.length}. Check for a missing or extra digit.`;
      return null;
    },
  },
  {
    id: "phone",
    page: "situation",
    stepId: "business",
    type: "text",
    label: "Main business phone",
    why: "So your specialist can reach the practice.",
    prefill: { value: "(617) 555-0142", source: BY_REP },
    help: {
      tip: "Use a number someone answers during the day.",
      where: ["The number patients call."],
      example: "(617) 555-0142",
    },
    validate: (v) =>
      v.replace(/\D/g, "").length === 10
        ? null
        : "A phone number has 10 digits, like (617) 555-0142.",
  },
  {
    id: "monthly",
    page: "usage",
    stepId: "usage",
    type: "select",
    required: true,
    label: "About how much will this site buy each month?",
    why: "It helps us set up the right account size. A rough guess is fine.",
    options: ["Under $5,000", "$5,000 to $25,000", "$25,000 to $100,000", "Over $100,000"],
    help: {
      tip: "A rough number is enough.",
      where: ["Look at your last three months of supply spending."],
      example: "If you spend about $3,000 a month, pick “Under $5,000”.",
    },
  },
  {
    id: "ordering",
    page: "usage",
    stepId: "usage",
    type: "radio",
    required: true,
    label: "How will you place orders?",
    why: "We set up the ordering tools that match.",
    options: ["Online", "By phone with my sales rep", "EDI or system-to-system"],
    help: {
      tip: "Most practices order online.",
      where: ["Ask whoever places orders today."],
      example: "EDI is when your software sends orders automatically.",
    },
  },
  {
    id: "programs",
    page: "usage",
    stepId: "flags",
    type: "radio",
    label: "Does the site take part in special purchasing programs, such as 340B?",
    why: "These programs need to be switched on for your account.",
    options: ["Yes", "No", "Not sure"],
    help: {
      tip: "If you are unsure, choose “Not sure” and your specialist will check.",
      where: ["Ask whoever manages program enrollment."],
      example: "340B pricing for eligible clinics.",
    },
  },
  {
    id: "edi",
    page: "usage",
    stepId: "flags",
    type: "radio",
    label: "Which EDI setup do you need?",
    why: "Your technology contact is matched to the right setup.",
    options: ["Orders only", "Orders and invoices", "Not sure"],
    showIf: (ans) => a(ans, "ordering") === "EDI or system-to-system",
    help: {
      tip: "Only asked because you chose EDI.",
      where: ["Ask your software vendor."],
      example: "“Orders and invoices” sends both automatically.",
    },
  },
  {
    id: "apContact",
    page: "practice-contacts",
    stepId: "payment",
    type: "text",
    required: true,
    label: "Who handles accounts payable?",
    fieldLabel: "Full name",
    why: "We send invoice questions to this person.",
    help: {
      tip: "The person who pays supplier bills.",
      where: ["Your office or finance manager."],
      example: "Priya Nair",
    },
  },
  {
    id: "payMethod",
    page: "payment",
    stepId: "payment",
    type: "radio",
    required: true,
    label: "How will you pay?",
    why: "It decides which bank documents we need.",
    options: ["Bank draft (ACH)", "Check by mail"],
    help: {
      tip: "Bank draft is the fastest.",
      where: ["Ask your finance contact."],
      example: "Bank draft takes payment from your account on the due date.",
    },
  },
  {
    id: "invoiceDelivery",
    page: "payment",
    stepId: "payment",
    type: "radio",
    label: "How should we deliver invoices?",
    why: "So bills reach the right inbox.",
    options: ["Email", "Paper with the delivery", "Download from the portal"],
    help: {
      tip: "Email is the most common choice.",
      where: [],
      example: "Email goes to the AP contact above.",
    },
  },
  {
    id: "shipTo",
    page: "locations",
    stepId: "locations",
    type: "text",
    blocker: true,
    required: true,
    label: "Ship-to address",
    why: "This is where deliveries go, and it is checked against your license.",
    prefill: {
      value: "415 Medical Center Drive, San Francisco, CA 02139",
      source: BY_REP,
    },
    help: {
      tip: "Use the street address, not a P.O. box.",
      where: ["The address deliveries arrive at."],
      example: "415 Medical Center Drive, San Francisco, CA 02139",
    },
    validate: (v) =>
      v.trim().length < 8 ? "Enter a full street address with city and state." : null,
  },
  {
    id: "receiver",
    page: "locations",
    stepId: "locations",
    type: "text",
    label: "Who receives deliveries?",
    fieldLabel: "Full name",
    why: "So the driver knows who to ask for.",
    help: { tip: "Whoever signs for packages.", where: [], example: "Your front desk lead" },
  },
  {
    id: "deliveryHours",
    page: "locations",
    stepId: "locations",
    type: "radio",
    required: true,
    label: "What hours can this location receive deliveries?",
    why: "So the driver arrives when someone can sign.",
    options: [
      "Weekdays, 8 AM to 4 PM",
      "Weekdays, 9 AM to 5 PM",
      "Weekdays, 7 AM to 3 PM",
      "Other",
    ],
    help: {
      tip: "Pick the hours someone is there to sign for a package.",
      where: [],
      example: "Weekdays, 8 AM to 4 PM",
    },
  },
  {
    id: "licenseAddr",
    page: "locations",
    stepId: "locations",
    type: "radio",
    required: true,
    label: "Is the address on your state license the same as the ship-to address?",
    why: "If not, we ask for a short letter to confirm the license covers this site.",
    options: ["Yes", "No"],
    help: {
      tip: "Compare the two addresses side by side.",
      where: ["The address is printed on your license."],
      example: "A license for 100 Main St does not match deliveries to 415 Medical Center Drive.",
    },
  },
  {
    id: "stateLicense",
    page: "license",
    stepId: "license",
    type: "text",
    label: "State medical license number",
    fieldLabel: "License number",
    why: "We confirm the license is current for the state we deliver to.",
    help: {
      tip: "It is printed on the license certificate.",
      where: ["Your state board website lists it.", "Check the certificate on the wall."],
      example: "MA-1234567",
    },
    validate: (v) =>
      /^[A-Za-z0-9-]{5,}$/.test(v.trim())
        ? null
        : "A license number is at least 5 letters or numbers.",
  },
  {
    id: "dea",
    page: "license",
    stepId: "license",
    type: "text",
    label: "DEA registration number",
    why: "Required because you will order controlled substances.",
    placeholder: "Two letters and seven digits",
    showIf: (ans) => yes(a(ans, "controlled")),
    help: {
      tip: "Two letters followed by seven digits.",
      where: ["Printed on your DEA certificate."],
      example: "AB1234567",
    },
    validate: (v) =>
      /^[A-Za-z]{2}\d{7}$/.test(v.trim())
        ? null
        : "A DEA number is 2 letters followed by 7 digits, like AB1234567.",
  },
  ...CUSTOMER_ASKS,
  ...PREPOPULATED_ASKS,
];

/** What we already hold about the practice is confirmed on its own part, before the questions. */
export const ASKS: Ask[] = RAW_ASKS.map((a) =>
  a.page === "situation" && a.prefill ? { ...a, page: "confirm-info" } : a,
);

export function visibleAsks(page: string, answers: Answers): Ask[] {
  return ASKS.filter((x) => x.page === page && (!x.showIf || x.showIf(answers)));
}

export const DOCS: DocSlot[] = [
  {
    id: "pl",
    page: "docs-financial",
    stepId: "financial-docs",
    title: "Profit and loss, and balance sheet",
    what: "Your income and expense report plus balance sheet.",
    period: "Most recent full fiscal year",
    example:
      "A PDF that lists income, expenses and what you own and owe on the last day of the year.",
    where:
      "Export from your accounting software (Reports, Profit and Loss) or ask your accountant.",
    why: "We use it to set a fair credit limit.",
  },
  {
    id: "ar",
    page: "docs-financial",
    stepId: "financial-docs",
    title: "Accounts receivable aging summary",
    what: "A list of what customers owe you and how old each bill is.",
    period: "Current month",
    example: "A one-page table with columns such as Current, 30 days, 60 days.",
    where: "Accounting software, under Reports, Aging Summary.",
    why: "It shows how quickly you collect.",
  },
  {
    id: "wholesaler",
    page: "docs-financial",
    stepId: "financial-docs",
    title: "Wholesaler statements",
    what: "Statements from your current main supplier.",
    period: "Last 3 months",
    example: "A monthly statement from your current wholesaler showing purchases and payments.",
    where: "Your current wholesaler's online account, under Statements.",
    why: "They show how you pay suppliers.",
  },
  {
    id: "usageDoc",
    page: "docs-financial",
    stepId: "usage",
    title: "Usage history or drug list",
    what: "A list of what you buy and how much.",
    period: "Last 6 months",
    example: "A spreadsheet or report with product names and quantities.",
    where: "Your inventory or ordering system, under Reports.",
    why: "At your size, it helps us stock the right products.",
    showIf: (ans) => ["$25,000 to $100,000", "Over $100,000"].includes(a(ans, "monthly")),
  },
  {
    id: "voided",
    page: "docs-financial",
    stepId: "financial-docs",
    title: "Voided check or bank letter",
    what: "A voided check, or a letter from your bank, showing the routing and account numbers.",
    period: "Current",
    example:
      "A check with VOID across the front, numbers clear and readable, or a bank letter on letterhead.",
    where:
      "Write VOID on a check, or ask your bank for a letter. Photos are fine if every number can be read.",
    why: "It lets us set up payments to match your bank account.",
  },
  {
    id: "licenseCopy",
    page: "docs-license",
    stepId: "license",
    title: "State medical license",
    what: "A copy of the license for this site.",
    period: "Current, not expired",
    example: "A scan of the certificate showing name, number, address and expiry.",
    where: "Download from your state board website or scan the certificate.",
    why: "We confirm it is valid before we ship.",
  },
  {
    id: "deaCopy",
    page: "docs-license",
    stepId: "license",
    title: "DEA registration certificate",
    what: "A copy of the DEA certificate for this site.",
    period: "Current, not expired",
    example: "A scan of the certificate showing the DEA number and expiry.",
    where:
      "Download from the DEA website or scan the certificate. A professional organization can also provide it.",
    why: "Required to order controlled substances.",
    showIf: (ans) => yes(a(ans, "controlled")),
  },
  {
    id: "attestation",
    page: "docs-license",
    stepId: "attestation",
    title: "Letter of attestation",
    what: "A signed letter saying the license covers this ship-to address.",
    period: "Current",
    example:
      "A short signed letter on practice letterhead naming the license, its address and the ship-to address.",
    where: "Write it yourself or ask your licensing board for a template.",
    why: "It validates a license whose address does not match where we ship.",
    showIf: (ans) => a(ans, "licenseAddr") === "No",
  },
  ...EXTRA_DOCS,
];

export function visibleDocs(page: string, answers: Answers): DocSlot[] {
  return DOCS.filter((d) => d.page === page && (!d.showIf || d.showIf(answers)));
}

// ── Agreements ───────────────────────────────────────────────────────────────

const NON_PILOT: SignDoc[] = FEATURES.nonPilotForms
  ? [
      {
        id: "csmp",
        group: "credit",
        title: "CSMP questionnaire",
        summary: "Not part of the Provider pilot (flag on).",
      },
      {
        id: "dua",
        group: "credit",
        title: "Data Use Agreement",
        summary: "Not part of the Provider pilot (flag on).",
      },
      {
        id: "pcd",
        group: "credit",
        title: "Pharmacy customer data",
        summary: "Not part of the Provider pilot (flag on).",
      },
      {
        id: "healthmart",
        group: "credit",
        title: "HealthMart application",
        summary: "Not part of the Provider pilot (flag on).",
      },
    ]
  : [];

export const SIGN_DOCS: SignDoc[] = [
  {
    id: "credit-app",
    group: "credit",
    title: "Credit application",
    summary: "Asks McKesson to extend credit and says how you will pay.",
  },
  {
    id: "terms",
    group: "credit",
    title: "Terms of sale",
    summary: "The rules for ordering, delivery, returns and payment.",
  },
  {
    id: "ach-auth",
    group: "credit",
    title: "ACH authorization",
    summary: "Lets McKesson collect payment from the bank account you provided.",
  },
  {
    id: "guarantee",
    group: "credit",
    title: "Personal guarantee (optional)",
    summary: "A promise that named people will cover unpaid balances if the practice does not.",
    optional: true,
    appliesTo: "Dr. Amit Patel and Dr. Neha Patel, if they choose to guarantee",
  },
  ...NON_PILOT,
  {
    id: "gpo-form",
    group: "gpo",
    title: "GPO membership forms",
    summary:
      "Links your account to your group purchasing organization. Prefilled with your account number and HIN.",
    showIf: (ans) => a(ans, "gpo") !== "No",
  },
  {
    id: "mfr-1",
    group: "mfr",
    title: "Manufacturer program form: Example Pharma A",
    summary: "Enrolls this site in Example Pharma A's program.",
    showIf: (ans) => a(ans, "mfr") !== "No",
  },
  {
    id: "mfr-2",
    group: "mfr",
    title: "Manufacturer program form: Example Pharma B",
    summary: "Enrolls this site in Example Pharma B's program.",
    showIf: (ans) => a(ans, "mfr") !== "No",
  },
];

export function signDocsFor(group: "credit" | "gpo" | "mfr", answers: Answers): SignDoc[] {
  return SIGN_DOCS.filter((d) => d.group === group && (!d.showIf || d.showIf(answers)));
}

const PARAGRAPHS = [
  "This agreement is between the customer named in your onboarding record and McKesson Corporation. By signing, the customer confirms that the information it gave during onboarding is accurate.",
  "The customer agrees to pay each invoice by its due date using the payment method it chose. Late payments may pause shipments until the account is current.",
  "McKesson may review the customer's account at any time and may change limits or terms with written notice. The customer may ask for a review of any change.",
  "The customer will keep its licenses and registrations current and will tell McKesson within 30 days if any of them change, lapse or are revoked.",
  "Either party may end this agreement with written notice. Amounts owed at that time remain due. Terms that by their nature continue will continue.",
  "Nothing in this agreement changes the terms of any other agreement between the customer and McKesson unless it says so.",
];

export function fullText(doc: SignDoc): string[] {
  return [doc.title, ...PARAGRAPHS, ...PARAGRAPHS.map((p, i) => `${i + 1}. ${p}`)];
}

// ── People ───────────────────────────────────────────────────────────────────

export const CONTACT_ROLES = [
  "Finance",
  "Business operations",
  "Regulatory",
  "Credit signatory",
  "GPO signatory",
  "Manufacturer signatory",
  "HIN contact for HIBIC",
] as const;

/** Workshop board defaults: who usually owns each task area. For assignment defaults only. */
export const TASK_AREAS = [
  "General practice info",
  "Purchasing",
  "Licensing",
  "Ownership info",
  "AP/Payments",
  "Financial documents",
  "Rebate processing",
  "System access",
  "Credit agreements",
  "GPO packet",
  "Manufacturer forms",
] as const;

export const AREA_OWNERS: Record<string, string[]> = {
  "General practice info": ["Primary contact"],
  Purchasing: ["Primary contact", "Business operations", "Regulatory"],
  Licensing: ["Primary contact", "Regulatory"],
  "Ownership info": ["Primary contact", "Business operations", "Finance"],
  "AP/Payments": ["Primary contact", "Business operations", "Finance"],
  "Financial documents": ["Primary contact", "Business operations", "Finance"],
  "Rebate processing": ["Primary contact", "Business operations", "Finance"],
  "System access": ["Primary contact", "Business operations"],
  "Credit agreements": ["Credit signatory"],
  "GPO packet": ["GPO signatory"],
  "Manufacturer forms": ["Manufacturer signatory"],
};

export function defaultTasksForRole(role: string): string[] {
  return TASK_AREAS.filter(
    (area) => AREA_OWNERS[area]?.includes(role) && !role.startsWith("Primary"),
  );
}

/** Simulation only: which team member already holds each section (section id to contact id). */
export const SEED_ASSIGNMENTS: Record<string, string> = {
  business: "c2",
  orders: "c2",
  finance: "c1",
  licensing: "c3",
  findocs: "c1",
  rebate: "c1",
  access: "c2",
};

/** Simulation only: what the team has already entered, so the primary contact sees real progress. */
export const SEED_ANSWERS: Record<string, string> = {
  legalName: "Patel Retina Specialists, LLC",
  dba: "Patel Ophthalmology",
  gln: "1100001234567",
  phone: "(415) 555-0100",
  shipTo: "1234 Medical Center Drive, Suite 200, San Francisco, CA 94102",
  receiver: "Front desk, Monday to Friday",
  monthly: "$5,000 to $25,000",
  apContact: "Priya Nair, accounts payable",
  payMethod: "Bank draft (ACH)",
  invoiceDelivery: "Email",
};
export const SEED_DOCS: Record<string, string> = {
  pl: "profit-and-loss-2025.pdf",
  ar: "ar-aging-november.pdf",
  wholesaler: "wholesaler-statement.pdf",
  voided: "voided-check.pdf",
  licenseCopy: "ca-medical-license.pdf",
};
export const SEED_ACTIVITY: Record<string, string> = {
  business: "Marcus has not started the ownership details yet.",
  orders: "Marcus entered monthly purchases on Dec 5. Still needs how you place orders.",
  finance: "Priya finished payment details on Dec 4.",
  findocs: "Priya uploaded four documents on Dec 4.",
  licensing:
    "Elena's link expired before she started. License details and documents are still to come.",
};

export const SEED_CONTACTS: Contact[] = [
  {
    id: "c1",
    name: "Priya Nair",
    email: "priya@patel-eye.example",
    phone: "(617) 555-0171",
    role: "Finance",
    tasks: defaultTasksForRole("Finance"),
    status: "Active",
    completed: ["Contacts"],
  },
  {
    id: "c2",
    name: "Marcus Webb",
    email: "marcus@patel-eye.example",
    phone: "(617) 555-0172",
    role: "Business operations",
    tasks: defaultTasksForRole("Business operations"),
    status: "Invited",
    completed: [],
  },
  {
    id: "c3",
    name: "Elena Ruiz",
    email: "elena@patel-eye.example",
    phone: "(617) 555-0173",
    role: "Regulatory",
    tasks: defaultTasksForRole("Regulatory"),
    status: "Link expired",
    completed: [],
  },
  {
    id: "c4",
    name: "Dr. Neha Patel",
    email: "neha@patel-eye.example",
    phone: "(617) 555-0174",
    role: "Credit signatory",
    tasks: ["Credit agreements"],
    status: "Invited",
    completed: [],
  },
  {
    id: "c5",
    name: "Raj Menon",
    email: "raj@patel-eye.example",
    phone: "(617) 555-0175",
    role: "GPO signatory",
    tasks: ["GPO packet"],
    status: "Active",
    completed: ["GPO packet"],
  },
  {
    id: "c6",
    name: "Lauren Chen",
    email: "lauren@patel-eye.example",
    phone: "(617) 555-0176",
    role: "Manufacturer signatory",
    tasks: ["Manufacturer forms"],
    status: "Invited",
    completed: [],
  },
];

/** Who in the practice usually provides each item, for "How to prepare". */
export interface ReadyItem {
  title: string;
  desc: string;
  why: string;
  step: StepId;
}
export const READY_GROUPS: { who: string; tab: string; role: string; items: ReadyItem[] }[] = [
  {
    who: "Practice owner or administrator",
    tab: "Practice owner",
    role: "Primary contact",
    items: [
      {
        title: "Legal name, DBA and GLN",
        desc: "Your legal business name, the name the public knows you by, and your 13-digit GLN.",
        why: "So approvals, labels and deliveries all match your records.",
        step: "business",
      },
      {
        title: "Who signs for the practice",
        desc: "The person with authority to sign credit agreements.",
        why: "So the right person gets the agreements, and nobody signs twice.",
        step: "contacts",
      },
      {
        title: "Your team",
        desc: "Team members who can handle finance, operations and licensing items.",
        why: "Each team member sees only their own items, so setup moves faster.",
        step: "contacts",
      },
    ],
  },
  {
    who: "Finance or accounting",
    tab: "Finance",
    role: "Finance",
    items: [
      {
        title: "Profit and loss, and balance sheet",
        desc: "For the most recent full fiscal year.",
        why: "We use it to set a fair credit limit.",
        step: "financial-docs",
      },
      {
        title: "Accounts receivable aging summary",
        desc: "A one-page summary for the current month.",
        why: "It shows how quickly you collect.",
        step: "financial-docs",
      },
      {
        title: "Voided check or bank letter",
        desc: "Routing and account numbers must be easy to read.",
        why: "It lets us set up payments to match your bank account.",
        step: "financial-docs",
      },
    ],
  },
  {
    who: "Business operations",
    tab: "Operations",
    role: "Business operations",
    items: [
      {
        title: "Estimated monthly purchases",
        desc: "A rough number is fine.",
        why: "It helps us set up the right account size.",
        step: "usage",
      },
      {
        title: "Usage history or drug list",
        desc: "Only if we ask, usually for larger accounts.",
        why: "It helps us stock the right products.",
        step: "usage",
      },
      {
        title: "How you place orders",
        desc: "Online, by phone, or by EDI.",
        why: "We set up the ordering tools that match.",
        step: "usage",
      },
    ],
  },
  {
    who: "Regulatory or licensing",
    tab: "Licensing",
    role: "Regulatory",
    items: [
      {
        title: "State medical license",
        desc: "The license number and a copy for each site.",
        why: "We confirm the license is current before we ship.",
        step: "license",
      },
      {
        title: "DEA registration",
        desc: "Only if you order controlled substances.",
        why: "Required to order controlled substances.",
        step: "license",
      },
      {
        title: "Letter of attestation",
        desc: "Only if the address on the license differs from the ship-to address.",
        why: "It validates a license whose address does not match where we ship.",
        step: "attestation",
      },
    ],
  },
];

// ── Notifications ────────────────────────────────────────────────────────────

export const NOTIFICATIONS: AppNotification[] = [
  {
    id: "n1",
    roles: ["primary"],
    text: "Elena Ruiz's invitation link expired. Send a new one.",
    time: "Today, 9:12 AM",
    step: "contacts",
    route: { name: "team" },
    action: "Resend the link",
  },
  {
    id: "n2",
    roles: ["primary", "finance"],
    text: "Your voided check needs another look.",
    time: "Today, 8:40 AM",
    step: "financial-docs",
  },
  {
    id: "n3",
    roles: ["finance"],
    text: "Please upload your financial documents.",
    time: "Yesterday",
    step: "financial-docs",
  },
  {
    id: "n4",
    roles: ["ops"],
    text: "Tell us what you buy and how you order.",
    time: "Yesterday",
    step: "usage",
  },
  {
    id: "n5",
    roles: ["regulatory"],
    text: "Add your state license number and copy.",
    time: "Yesterday",
    step: "license",
  },
  {
    id: "n6",
    roles: ["credit", "primary"],
    text: "Your credit agreements are ready to sign.",
    time: "Today, 7:55 AM",
    step: "review-sign",
  },
  {
    id: "n7",
    roles: ["gpo"],
    text: "Your GPO forms are ready to sign.",
    time: "Today, 10:02 AM",
    step: "gpo-sign",
  },
  {
    id: "n8",
    roles: ["manufacturer"],
    text: "Manufacturer forms that apply to you are ready.",
    time: "Today, 10:20 AM",
    step: "mfr-sign",
  },
  {
    id: "n9",
    roles: ["manufacturer"],
    text: "A manufacturer will email you separately.",
    time: "Today, 10:21 AM",
    step: "mfr-email",
  },
  {
    id: "n11",
    roles: ["primary", "gpo"],
    text: "McKesson received your documents.",
    time: "Mon",
    step: "status",
  },
];

export function notificationsFor(role: RoleId): AppNotification[] {
  return NOTIFICATIONS.filter((n) => n.roles.includes(role));
}

// ── Status page ──────────────────────────────────────────────────────────────

export const STATUS_TABS = [
  "Pricing",
  "Account",
  "Credit",
  "Regulatory",
  "Technology",
  "Contract",
] as const;

export const COMMS_LOG = [
  { when: "Dec 1, 10:20 AM", text: "Welcome to McKesson OnBoard." },
  { when: "Dec 2, 9:05 AM", text: "Your specialist, Tiffany Ritz, introduced herself." },
  { when: "Dec 5, 2:30 PM", text: "We received your business information." },
];
