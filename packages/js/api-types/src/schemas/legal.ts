// Author: Mehzabeen Malik
import { z } from "zod";

// Legal documents the portal shows on its own pages (GET /legal/:slug).
// Mirrors `LegalDocument` in mckesson-onboard-shared-api. The text comes from a content
// source the BFF is configured with (McKesson.com today, a CMS later), so
// these shapes are the contract every source fills.

// The documents the portal knows. The slug is the page's path: /legal/<slug>.
export const LEGAL_DOCUMENT_SLUGS = ["terms-of-use", "privacy-notice", "do-not-sell"] as const;
export const LegalDocumentSlugEnum = z.enum(LEGAL_DOCUMENT_SLUGS);
export type LegalDocumentSlug = z.infer<typeof LegalDocumentSlugEnum>;

export const LegalSectionSchema = z.object({
  // "1. Introduction and Acceptance"; null for text before the first heading.
  heading: z.string().nullable(),
  // Sanitised HTML: p, br, strong, b, em, i, u, a (href), ul, ol, li and tables.
  html: z.string(),
});
export type LegalSection = z.infer<typeof LegalSectionSchema>;

export const LegalDocumentSchema = z.object({
  slug: LegalDocumentSlugEnum,
  title: z.string(),
  // As published, e.g. "May 12, 2023"; null when the source has none.
  lastUpdated: z.string().nullable(),
  sections: z.array(LegalSectionSchema),
  // Set when the document is a page to embed (OneTrust's Do Not Sell request
  // form) rather than text; https only.
  embedUrl: z
    .string()
    .url()
    .refine((url) => url.startsWith("https://"), "https only")
    .nullable()
    .default(null),
});
export type LegalDocument = z.infer<typeof LegalDocumentSchema>;
