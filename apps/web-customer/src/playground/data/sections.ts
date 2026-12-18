// The parts of onboarding the primary contact can hand to a team member. Assignment happens per
// section, never per question. The same sections show on Welcome (before Start) and at the top
// of each wizard page, so the owner can decide up front or the moment they reach a section.

export interface PrepSection {
  id: string;
  title: string;
  /** The role that usually handles it, used to suggest a team member. */
  role: string;
  /** Team roles that can own this category. The practice lead can always keep it. */
  eligible: string[];
  pages: string[];
  /** What the person needs to have. Items marked "depends" only apply after certain answers. */
  needs: { text: string; depends?: string }[];
  /** What we already hold, so the owner knows how little is left. */
  onFile?: string;
}

/** The practice lead's own category. It starts with the practice lead and can be handed off. */
export const PRACTICE: PrepSection = {
  id: "practice",
  title: "General practice info",
  role: "Practice lead",
  eligible: ["Business operations", "Finance", "Regulatory"],
  pages: ["confirm-info", "situation", "practice-contacts"],
  needs: [],
};

export const PREP_SECTIONS: PrepSection[] = [
  {
    id: "orders",
    title: "Purchasing",
    role: "Business operations",
    eligible: ["Business operations", "Regulatory"],
    pages: ["usage", "controlled", "locations"],
    needs: [
      { text: "Your planned first order date and a rough monthly purchase amount" },
      { text: "How you place orders, your EDI setup if you use EDI, and your DSCSA provider" },
      { text: "Whether this site orders controlled substances" },
      { text: "The ship-to name and address, and who receives deliveries" },
      { text: "Whether you take part in programs such as 340B" },
      {
        text: "Usage history or drug list for the last 6 months",
        depends: "Only if you buy $25,000 or more a month",
      },
    ],
  },
  {
    id: "licensing",
    title: "Licensing",
    role: "Regulatory",
    eligible: ["Regulatory"],
    pages: ["license", "docs-license"],
    needs: [
      { text: "NPI numbers (Type I and Type II), plus REMS and LOA details" },
      { text: "State medical license number and a current copy" },
      {
        text: "DEA registration number and certificate",
        depends: "Only if this site orders controlled substances",
      },
      {
        text: "Signed letter of attestation",
        depends: "Only if the address on your license differs from the ship-to address",
      },
    ],
  },
  {
    id: "business",
    title: "Ownership info",
    role: "Business operations",
    eligible: ["Business operations", "Finance"],
    pages: ["business"],
    needs: [
      { text: "When the practice was established and when the current owners took over" },
      { text: "Who owns it, their ownership %, and the last 4 of each owner's SSN" },
      { text: "The controlling entity and corporate hierarchy" },
    ],
  },
  {
    id: "finance",
    title: "AP / Payments",
    role: "Finance",
    eligible: ["Business operations", "Finance"],
    pages: ["payment"],
    needs: [
      { text: "Who pays, how you will pay and how to deliver invoices" },
      { text: "Bank name, ABA routing number, account number, address and phone" },
    ],
  },
  {
    id: "findocs",
    title: "Financial documents",
    role: "Finance",
    eligible: ["Business operations", "Finance"],
    pages: ["docs-financial"],
    needs: [
      { text: "Profit and loss, and balance sheet, for the last full fiscal year" },
      { text: "Business bank statements and tax returns" },
      { text: "Accounts receivable aging summary for this month" },
      { text: "Wholesaler statements for the last 3 months" },
      { text: "Voided check or bank letter", depends: "If you pay by bank draft (ACH)" },
    ],
  },
  {
    id: "rebate",
    title: "Rebate processing",
    role: "Finance",
    eligible: ["Business operations", "Finance"],
    pages: ["rebate"],
    needs: [
      { text: "How we reach you about rebates" },
      { text: "How you want rebate payments sent" },
    ],
  },
  {
    id: "access",
    title: "System access",
    role: "Business operations",
    eligible: ["Business operations"],
    pages: ["access"],
    needs: [{ text: "Who needs McKesson Connect and Customer Center access" }],
  },
];

export function sectionOfPage(pageId: string): PrepSection | undefined {
  return PREP_SECTIONS.find((s) => s.pages.includes(pageId));
}

/**
 * What Dr. Patel needs to have ready, written for his practice. These follow what the sales rep
 * and LexisNexis already told us: an independent retina practice with one site, about $25,000 a
 * month, new to McKesson, no ownership change, paying by bank draft. Nothing that depends on an
 * answer he would not give shows up here.
 */
export const PATEL_NEEDS: Record<string, { text: string; depends?: string }[]> = {
  orders: [
    {
      text: "Your planned first order date",
      depends: "We estimate about $25,000 a month of retina and specialty drugs",
    },
    { text: "Your DSCSA third-party provider", depends: "EDI is not requested, so no EDI setup" },
    { text: "Who receives deliveries at your San Francisco office" },
  ],
  licensing: [
    { text: "Your NPI numbers (Type I and Type II), plus REMS and LOA details" },
    { text: "Your California medical license number and a current copy" },
  ],
  business: [
    { text: "The year the practice was established and the year you became owner" },
    { text: "Each owner's ownership % and the last 4 of their SSN", depends: "You are the owner" },
  ],
  finance: [
    { text: "Who pays and how to deliver invoices" },
    { text: "Bank name, ABA routing number, account number, address and phone" },
  ],
  findocs: [
    { text: "Profit and loss, and balance sheet, for the last full fiscal year" },
    { text: "Business bank statements and tax returns" },
    { text: "Accounts receivable aging summary for this month" },
    { text: "Regional Medical Supply statements for the last 3 months" },
    { text: "A voided check or bank letter", depends: "For payment by bank draft (ACH)" },
  ],
  rebate: [
    { text: "How we reach you about rebates", depends: "We have email on file" },
    { text: "How you want rebate payments sent" },
  ],
  access: [{ text: "Who needs RetinaOS and Customer Center access" }],
};
