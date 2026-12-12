// Author: Mehzabeen Malik
//
// The portal's legal documents (GET /legal/:slug on bff-customer). Public: no
// token or cookie is needed. The BFF reads the text from its configured
// content source and sanitises it; the response is validated with the shared
// Zod schema.

import {
  API_PATHS,
  buildPath,
  ErrorEnvelopeSchema,
  LegalDocumentSchema,
  WEB_ENV,
  type LegalDocument,
  type LegalDocumentSlug,
} from "@mckesson/api-types";

export class LegalDocumentError extends Error {
  readonly status: number;
  // The request's correlation ID from the error envelope, to quote to support.
  readonly reference: string | undefined;

  constructor(status: number, reference?: string) {
    super(`HTTP ${status}`);
    this.name = "LegalDocumentError";
    this.status = status;
    this.reference = reference;
  }
}

export async function fetchLegalDocument(slug: LegalDocumentSlug): Promise<LegalDocument> {
  const response = await fetch(
    `${WEB_ENV.apiBaseUrl}${buildPath(API_PATHS.legalDocument, { slug })}`,
    { headers: { Accept: "application/json" } },
  );
  if (!response.ok) {
    let reference: string | undefined;
    try {
      reference = ErrorEnvelopeSchema.parse(await response.json()).error.reference;
    } catch {
      reference = response.headers.get("x-request-id") ?? undefined;
    }
    throw new LegalDocumentError(response.status, reference);
  }
  return LegalDocumentSchema.parse(await response.json());
}
