import { getEnv, LEGAL_DOCUMENT_SLUGS, type LegalDocumentSlug } from "@mckesson/api-types";

// External destinations on the sign-in screens, from configuration. Links
// still TBC render as plain text until set; the contact links default to
// McKesson's contact page.
// Only https: and mailto: links are rendered; anything else (javascript:,
// data:, a typo) is treated as unset.
function optionalUrl(key: string): string | undefined {
  const value = getEnv(key, "").trim();
  return /^(https:\/\/|mailto:)/i.test(value) ? value : undefined;
}

const CONTACT_US_URL = "https://www.mckesson.com/contact-us/";

export const SIGNIN_LINKS = {
  get helpCentre() {
    return optionalUrl("VITE_HELP_CENTRE_URL");
  },
  // "Contact Us" / "Contact McKesson": McKesson's contact page by default.
  get contactMcKesson() {
    return urlOr("VITE_CONTACT_MCKESSON_URL", CONTACT_US_URL);
  },
  get contactRepresentative() {
    return optionalUrl("VITE_CONTACT_REPRESENTATIVE_URL");
  },
  get support() {
    return optionalUrl("VITE_SUPPORT_URL");
  },
  // "Contact IT Support": the same contact page by default.
  get itSupport() {
    return urlOr("VITE_IT_SUPPORT_URL", CONTACT_US_URL);
  },
};

// Where McKesson publishes each legal document, for any not shown in the portal.
const PUBLISHED_LEGAL_URLS: Record<LegalDocumentSlug, string> = {
  "terms-of-use": "https://www.mckesson.com/utility/terms-of-use/",
  "privacy-notice": "https://www.mckesson.com/utility/privacy-notice/",
  "do-not-sell":
    "https://privacyportal.onetrust.com/webform/599133ba-bafa-4e24-8173-6e59b6c96dab/f081c4ff-0e3b-4d07-a79f-30effc0fc255",
};

// Legal documents still linked on McKesson's site instead of the portal's
// /legal page: VITE_LEGAL_EXTERNAL_DOCUMENTS, comma-separated slugs or "none".
// Default: the Privacy Notice, until bff-customer has McKesson's copy of it
// (see app/legal/supplied/README.md there).
export function externalLegalDocuments(): ReadonlySet<LegalDocumentSlug> {
  const raw = getEnv("VITE_LEGAL_EXTERNAL_DOCUMENTS", "privacy-notice").trim().toLowerCase();
  if (raw === "none") return new Set();
  return new Set(
    raw
      .split(",")
      .map((slug) => slug.trim())
      .filter((slug): slug is LegalDocumentSlug =>
        (LEGAL_DOCUMENT_SLUGS as readonly string[]).includes(slug),
      ),
  );
}

// Where a legal document's links go: the portal's page (`to`), or McKesson's
// site in a new tab (`href`) while it is listed in VITE_LEGAL_EXTERNAL_DOCUMENTS.
export function legalLink(
  slug: LegalDocumentSlug,
): { to: `/legal/${LegalDocumentSlug}`; href?: never } | { href: string; to?: never } {
  return externalLegalDocuments().has(slug)
    ? { href: PUBLISHED_LEGAL_URLS[slug] }
    : { to: `/legal/${slug}` };
}

// A configured URL, else the default.
function urlOr(key: string, fallback: string): string {
  return optionalUrl(key) ?? fallback;
}
